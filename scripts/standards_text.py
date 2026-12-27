#!/usr/bin/env python3
"""The "Legal Standard" sections of written rulings, found and cut into units, for the Legal Standard drafter.

read_doc(raw) reads an opinion text (opinions_text/*.txt, the court's PDF as pypdf extracted it) into headings and
paragraphs. CM/ECF stamps and page-number lines come out (every line keeps the CM/ECF page it sits on); footnotes come
out of the body and are kept by number (a footnote can run onto the next page); the flattened footnote markers come out
of the body only where their digits match a footnote on that page; wrapped lines are joined; a line-end hyphen is kept
when it is a real hyphen ("well-pleaded") and dropped when it splits a word; spacing artifacts are repaired ("Iqbal ,",
"( 5th", "599– 600", "T -Mobile"); paragraph breaks come from short lines that end a sentence, indents, and headings;
headings are told apart from the caption, the title ("ORDER AND REASONS"), the signature block, and short citation lines.

standard_blocks(doc) returns every standard block in the ruling: (a) the section under a heading that names a standard
("Legal Standard", "Standard of Review", "Rule 12(b)(6)", "Summary Judgment Standard", "Applicable Law" when its text
states a standard), one block per sub-heading, ending at the next heading of the same or a higher level or at a heading
that turns to the case; (b) the leading paragraphs under "Discussion" or "Law and Analysis" that state a standard without
a heading of their own (method 'lead'); (c) a section that states two standards cut at the paragraph where the second
begins (method 'split'). A block ends before a paragraph that is about the case. Each paragraph is cut into units
(split_units: a sentence with the citation sentences that support it) with the CM/ECF page each unit starts on. A
footnote that holds only citations to authority is read back after the sentence that cites it, so the standard of a
judge who cites in footnotes comes with its authorities; other footnotes are not part of blocks.

topic_scores(text, heading) scores a passage for each standard in TOPICS from rule numbers, statutes, the standard's
own phrases, and the authorities it rests on. case_terms(doc, title) and is_specific(unit, terms) tell a sentence about
this case ("Joseph does not allege", "Here, the complaint", "Plaintiffs argue") from a general statement of law.

Standard library only. Every pattern runs in linear time on long inputs (tests/test_standards_text.py). The text is
data from court PDFs: nothing in it is acted on.

CLI: python scripts/standards_text.py <path or case|doc> [...]   prints each block: topic, heading, pages, units.
"""
from __future__ import annotations

import bisect
import json
import re
import unicodedata
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "opinions_text"
VOCAB_FILE = ROOT / "data" / "scorecard_vocab.json"

# ------------------------------------------------------------------------------------------------ the standards

TOPICS: list[tuple[str, str, str]] = [
    ("r12b6", "Rule 12(b)(6)", "Motions to dismiss for failure to state a claim"),
    ("r12b1", "Rule 12(b)(1)", "Motions to dismiss for lack of subject-matter jurisdiction"),
    ("r12b2", "Rule 12(b)(2)", "Motions to dismiss for lack of personal jurisdiction"),
    ("r12b3", "Rule 12(b)(3)", "Motions to dismiss for improper venue"),
    ("r12b5", "Rule 12(b)(4)-(5)", "Motions to dismiss for insufficient process or service of process"),
    ("r12c", "Rule 12(c)", "Motions for judgment on the pleadings"),
    ("r12e", "Rule 12(e)", "Motions for a more definite statement"),
    ("r12f", "Rule 12(f)", "Motions to strike"),
    ("r9b", "Rule 9(b)", "Pleading fraud with particularity"),
    ("r56", "Rule 56", "Motions for summary judgment"),
    ("r56d", "Rule 56(d)", "Requests to defer summary judgment for discovery"),
    ("remand", "Remand", "Removal and motions to remand"),
    ("joinder", "Improper joinder", "Improper joinder"),
    ("arbitration", "Arbitration", "Motions to compel arbitration"),
    ("daubert", "Rule 702", "Motions to exclude expert testimony"),
    ("limine", "Motions in limine", "Motions in limine"),
    ("injunction", "Injunctions", "Preliminary injunctions and temporary restraining orders"),
    ("recon", "Reconsideration", "Motions to reconsider an interlocutory order (Rule 54(b))"),
    ("r59e", "Rule 59(e)", "Motions to alter or amend a judgment"),
    ("r60b", "Rule 60(b)", "Motions for relief from a judgment or order"),
    ("amend", "Leave to amend", "Motions for leave to amend (Rule 15(a))"),
    ("r16b4", "Rule 16(b)(4)", "Motions to modify a scheduling order"),
    ("transfer", "Transfer", "Motions to transfer venue (28 U.S.C. § 1404(a))"),
    ("fsc", "Forum-selection clauses", "Motions to enforce a forum-selection clause"),
    ("fnc", "Forum non conveniens", "Motions to dismiss for forum non conveniens"),
    ("stay", "Stay of proceedings", "Motions to stay proceedings"),
    ("stayappeal", "Stay pending appeal", "Motions to stay a judgment or order pending appeal"),
    ("staydisc", "Stay of discovery", "Motions to stay discovery"),
    ("default", "Default judgment", "Motions for default judgment"),
    ("fees", "Attorney's fees", "Motions for attorney's fees"),
    ("compel", "Motions to compel", "Motions to compel discovery"),
    ("protective", "Protective orders", "Motions for a protective order or to quash"),
    ("newtrial", "New trial", "Motions for a new trial"),
    ("jmol", "Rule 50", "Motions for judgment as a matter of law"),
    ("classcert", "Class certification", "Motions for class certification"),
    ("flsa", "FLSA collective actions", "Motions to certify or decertify a collective action (29 U.S.C. § 216(b))"),
    ("settlement", "Settlement approval", "Motions to approve a class or collective-action settlement"),
    ("mjreview", "Rule 72(a)", "Appeals of a magistrate judge's order"),
    ("rrreview", "Rule 72(b)", "Objections to a report and recommendation"),
    ("qi", "Qualified immunity", "Qualified immunity"),
    ("sanctions", "Rule 11", "Motions for sanctions under Rule 11"),
    ("spoliation", "Spoliation", "Motions for spoliation sanctions"),
    ("r37b", "Rule 37(b)", "Motions for sanctions for failure to obey a discovery order"),
    ("s1927", "Section 1927 and inherent power", "Motions for sanctions under 28 U.S.C. § 1927 or the court's inherent power"),
    ("r41b", "Rule 41(b)", "Motions to dismiss for failure to prosecute or to comply with an order"),
    ("intervene", "Intervention", "Motions to intervene"),
    ("bkappeal", "Bankruptcy appeals", "Appeals from the bankruptcy court"),
    ("abstain", "Abstention", "Abstention"),
    ("interlocutory", "Section 1292(b)", "Certification for interlocutory appeal"),
    ("other", "Other", "Other standards"),
]
TOPIC_KEYS = [t[0] for t in TOPICS]

# ------------------------------------------------------------------------------------------------ data shapes


@dataclass
class Para:
    kind: str                 # 'h' heading | 'p' body paragraph
    text: str                 # cleaned, one line
    page: int                 # CM/ECF page where it starts
    label: str = ""           # heading label like 'II.', 'A.', '1.', '' if none
    level: int = 0            # headings: 1 for the top level; body paragraphs: 0
    breaks: list = field(default_factory=list, repr=False)  # [(offset in text, page)] where a later page starts
    notes: list = field(default_factory=list, repr=False)   # [(offset in text, footnote number)] markers taken out
    narrow: bool = field(default=False, repr=False)         # its lines wrap short of the margin (an indented quotation)
    quotes: list = field(default_factory=list, repr=False)  # [offset in text] where an indented quotation opens


@dataclass
class Doc:
    paras: list
    footnotes: dict
    pages: int
    caption: list = field(default_factory=list, repr=False)  # caption lines (parties), page 1
    title: str = ""           # the document's title line, e.g. "ORDER AND REASONS"


@dataclass
class Unit:
    text: str
    page: int
    notes: tuple = ()         # footnotes whose citations were read back into the unit
    block: bool = False       # holds a block quotation, set in quotation marks (see _mark_quotes)
    qstart: int = -1          # where in text an indented quotation opens (Para.quotes), else -1

    @property
    def aside(self) -> tuple:
        """(start, end) in text of each aside naming this case's party inside a rule ("The proponent of federal court
        jurisdiction—in this case, the Plaintiff—bears the burden ..."); strip_asides() takes them out."""
        return aside_spans(self.text)


@dataclass
class Block:
    topic: str
    heading: str
    paras: list               # list[list[Unit]]
    start: int                # index into Doc.paras of the block's first paragraph
    end: int                  # index after its last paragraph
    method: str               # 'heading' | 'lead' | 'split'
    conf: float


# ------------------------------------------------------------------------------------------------ vocabulary

_VOCAB: dict | None = None


def vocab() -> dict:
    """Word counts over the opinion texts (data/scorecard_vocab.json, written by scorecard.py), used to rejoin words
    that PDF extraction split ("Th e Court", "discreti on") and to drop a line-end hyphen that splits a word. Empty
    when the file is missing; the document's own counts are used then."""
    global _VOCAB
    if _VOCAB is None:
        try:
            _VOCAB = json.loads(VOCAB_FILE.read_text(encoding="utf-8")).get("words", {})
        except (OSError, ValueError):
            _VOCAB = {}
    return _VOCAB


def set_vocab(words: dict | None) -> None:
    """Use these word counts (tests; a caller with its own counts). None reloads the file on next use."""
    global _VOCAB
    _VOCAB = words


WORD_RE = re.compile(r"[A-Za-z]+")


def _counts(text: str) -> dict:
    c: dict = {}
    for w in WORD_RE.findall(text):
        w = w.lower()
        c[w] = c.get(w, 0) + 1
    return c


class _Words:
    """Word frequencies: the corpus counts when available, else the document's own (scaled)."""

    def __init__(self, local):
        """local: the document's counts, or a function giving them (called only when the corpus counts are missing)."""
        self.g = vocab()
        self.local = local() if callable(local) and not self.g else (local if not callable(local) else {})

    def get(self, w: str) -> int:
        w = w.lower()
        if self.g:
            return self.g.get(w, 0)
        return self.local.get(w, 0) * 20


_TWO_LETTER_WORDS = {"am", "an", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is", "it", "me", "my", "no", "of",
                     "on", "or", "so", "to", "up", "us", "we", "id", "re", "ex", "vs", "mr", "ms", "dr", "st", "co", "jr",
                     "sr", "ok", "oh", "eh", "ad", "ab", "al", "ch", "pp", "ll", "ii", "iv", "vi", "ix", "xi", "et", "de",
                     "du", "la", "le", "da", "di", "el", "en", "un", "na", "pa", "ca", "fn", "nd", "rd", "th", "cv", "cr",
                     "pg", "wl", "uk", "ed", "nw", "ne", "se", "sw"}


_STRAY_NEXT_RE = re.compile(r" ([a-z]{2,20})(?![A-Za-z])")


def _joins_next(a: str, b: str, words: _Words, text: str, k: int) -> bool:
    """Does b, a stray letter or two after the word a, begin the word at text[k:] (" onmoving") rather than end a?
    So when a stands as a word more often than a + b does and the next word is a fragment that b completes."""
    if len(b) > 2:
        return False
    m = _STRAY_NEXT_RE.match(text, k)
    if not m:
        return False
    c = m.group(1)
    fbc = words.get(b + c)
    return fbc >= 20 and words.get(c) * 4 < fbc and words.get(a) > words.get(a + b)


def _should_join(a: str, b: str, words: _Words) -> bool:
    joined = a + b
    fj = words.get(joined)
    if fj < 20:
        return False
    fa, fb = words.get(a), words.get(b)
    la, lb = a.lower(), b.lower()
    if la in ("a", "i") or lb in ("a", "i"):
        if la == "i" and a == "i":       # a lowercase "i" is never a word in prose ("i s a Motion")
            return True
        if la == "a" and b in _A_TAILS:  # "a nd", "a ll", "a ny": the two letters are no word after "a"
            return True
        return min(fa, fb) * 4 < fj and min(fa, fb) < 50
    if len(a) == 1 or len(b) == 1:
        return True
    if len(a) == 2 and a.islower() and la not in _TWO_LETTER_WORDS and fj >= 50:
        return True          # "pl us", "po wer": two letters that are no word
    return min(fa, fb) * 4 < fj


_A_BEFORE_RX = re.compile(r"(?:^|[^A-Za-z])[Aa] $")
# the rest of "and", "all", "any" after a stray space ("(quotation a nd alteration omitted)", "examine[s] a ll factual
# allegations"): after "a" the two letters are never a word of their own
_A_TAILS = ("nd", "ll", "ny")
# "a n order", "a n industrial": "an" before a word that begins with a vowel
_AN_NEXT_RX = re.compile(r" [aeiou][a-z]{2,}")
_LOWER_NEXT_RX = re.compile(r" [a-z]")


def _joins(a: str, b: str, words: _Words, text: str, k: int) -> bool:
    """Are a and b, at text[k], one word that a stray space split?"""
    if len(b) == 1 and b in "pnv" and text[k + len(a) + 2: k + len(a) + 3] == ".":
        return False    # "at p. 68", "at n. 4": an abbreviation
    fj = words.get(a + b)
    if a in ("a", "A") and b == "n":
        return bool(_AN_NEXT_RX.match(text, k + 3))     # "a n order" is "an order"; "a n. 4" and "a n d" stay
    if a == "A" and b in ("s", "t"):
        return bool(_LOWER_NEXT_RX.match(text, k + 3))  # "A s a defense to § 1983 claims", "A t the hearing"
    if a.lower() == "th" and len(b) >= 2 and fj >= 200:
        return True     # "th at", "Th is": "th" is no word (the pair never starts after a digit, as in "5th")
    if a == "re" and len(b) >= 3 and fj >= 100 and not _A_BEFORE_RX.search(text[max(0, k - 3):k]):
        return True     # "the re moving party", "may re ly", not "they a re liable"
    fa = words.get(a)
    if a.islower() and len(a) >= 5 and fa < 30 and fj > fa and fj >= 20:
        return True     # "rehabili tate": a fragment rarer than the word it begins
    if not _should_join(a, b, words):
        return False
    # nor a capitalized word joined to a common word ("Wal-Mart in"), unless the capitalized part is itself a
    # fragment ("Procedu re")
    return not (a[0].isupper() and len(a) > 3 and len(b) > 1 and words.get(b) > 2000 and fa * 40 >= fj)


# a word and the next (the next in a lookahead, so that each word is tried as the first of a pair)
_SPLIT_PAIR = re.compile(r"(?<![A-Za-z0-9.'’§])([A-Za-z]{1,20}) (?=([a-z]{1,20})(?![A-Za-z]))")


# a bracketed letter that opens a word and the rest of the word after a stray space ("“[t] he plain language"); not a
# bracketed letter after a word ("require[s] from") or a bracketed article ("[a] party")
_BRACKET_SPLIT = re.compile(r"(?<![A-Za-z\]])\[([A-Za-z])\] ([a-z]{1,20})(?![A-Za-z])")
# a bracketed letter right before a run of letters: the first letter of that word ("[i]s")
_BRACKET_HEAD = re.compile(r"\[([A-Za-z])\]$")


def repair_words(text: str, words: _Words | None = None) -> str:
    """Rejoin words split by a stray space ("Th e Court", "discreti on", "s ee Celotex", "[t] he")."""
    if words is None:
        words = _Words(_counts(text))
    if "] " in text:
        text = _BRACKET_SPLIT.sub(lambda m: "[%s]%s" % (m.group(1), m.group(2))
                                  if _should_join(m.group(1), m.group(2), words) else m.group(0), text)
    out = []
    pos = 0
    for m in _SPLIT_PAIR.finditer(text):
        a, b = m.group(1), m.group(2)
        if m.start() < pos:
            continue
        # The letters after a bracketed letter are the rest of its word: "[i]s an" is "is an", not "s an" ("san"),
        # and "[t]o the" is not "othe"; "[T]h e" is still "The".
        h = _BRACKET_HEAD.search(text, max(0, m.start() - 3), m.start()) if text[m.start() - 1:m.start()] == "]" else None
        whole = h.group(1) + a if h else a
        if _joins_next(whole, b, words, text, m.end() + len(b)):
            continue        # "the n onmoving": the stray letter begins the next word, not this one ("then")
        if _joins(whole, b, words, text, m.start() - (len(whole) - len(a))):
            out.append(text[pos:m.start()])
            out.append(a + b)
            pos = m.end() + len(b)
    if not out:
        return text
    out.append(text[pos:])
    return "".join(out)


# ------------------------------------------------------------------------------------------------ page structure

# The CM/ECF stamp, wherever it falls (pypdf can glue it to the line before or cut it in two).
STAMP_RE = re.compile(r"Case\s+\d:\d\d-[a-z]{2}-\d{3,5}\S*\s+Document\s+\S+\s+Filed\s+\S+\s+Page\s+(\d+)\s+of\s+(\d+)")
PAGE_NUM_RE = re.compile(r"^\s*(?:[-–—]\s*)?(?:Page\s*(?:\|\s*)?)?(\d{1,3})(?:\s*(?:of|/)\s*\d{1,3})?(?:\s*[-–—])?\s*$", re.I)
BLANK_RE = re.compile(r"^\s*$")

# A footnote line: its number, then its text.
FN_LINE_RE = re.compile(r"^\s{0,8}(\d{1,3})(?:\s+|(?=[A-Z“\"‘(\[]))(\S.*)$")
# Sentence-ending punctuation at the end of a line (a closing quote, bracket, or marker may follow).
END_SENT_RE = re.compile(r"[.?!:][”’\"')\]]*\s*$")
OPEN_END_RE = re.compile(r"[.?!)”\"’\]:]\s*$")

TITLE_WORDS = {
    "ORDERANDREASONS", "ORDERREASONS", "ORDER", "ORDERS", "ORDERSANDREASONS", "MEMORANDUMOPINION", "MEMORANDUMORDER",
    "MEMORANDUMRULING", "MEMORANDUMANDORDER", "MEMORANDUMOPINIONANDORDER", "ORDERANDOPINION", "OPINION",
    "OPINIONANDORDER", "REASONSFORJUDGMENT", "REASONSFORRULING", "REASONSFORORDER", "FINDINGSOFFACTANDCONCLUSIONSOFLAW",
    "MEMORANDUM", "RULING", "JUDGMENT", "ORDERANDJUDGMENT", "ORDERANDREASONSONMOTION", "AMENDEDORDERANDREASONS",
    "ORDERONMOTION", "ORDERANDREASON", "SUPPLEMENTALORDERANDREASONS", "MEMORANDUMDECISION", "DECISION",
    "ORDERREASONSANDJUDGMENT", "ORDERANDREASONSANDJUDGMENT", "CORRECTEDORDERANDREASONS", "REVISEDORDERANDREASONS",
}
TITLE_START_RE = re.compile(r"^(?:ORDER(?:AND|&)?REASONS|MEMORANDUM(?:OPINION|ORDER|RULING)|FINDINGSOFFACT|ORDERANDOPINION|AMENDED"
                            r"ORDER|ORDERON|ORDER(?:TO|GRANTING|DENYING|REGARDING|ADOPTING|DISMISSING|REMANDING|STAYING|"
                            r"SETTING|VACATING|OVERRULING|SUSTAINING|APPROVING|CERTIFYING|COMPELLING|STRIKING|TRANSFERRING))")
CAPTION_MARK_RE = re.compile(
    r"\b(?:CIVIL\s+ACTION|CIV\.\s*ACTION|CIVIL\s+DOCKET|NUMBER|NO\.|NOS\.|NO:|SECTION|SECT\.|JUDGE|MAGISTRATE|MAG\.|DIVISION|"
    r"REF(?:ERS)?\s*(?:TO)?:|PERTAINS\s+TO|APPLIES\s+TO|THIS\s+DOCUMENT\s+RELATES|CONSOLIDATED|C/W|ALL\s+CASES|"
    r"UNITED\s+STATES\s+DISTRICT\s+COURT|EASTERN\s+DISTRICT\s+OF\s+LOUISIANA)", re.I)
VERSUS_RE = re.compile(r"^\s*(?:\*\s*)?(?:VERSUS|VS\.?|V\.|v\.|versus|Versus)(?=\s|$|\*)")

# ------------------------------------------------------------------------------------------------ text repairs

_MARK = "\ue000"      # footnote marker sentinel: _MARK + number + _MARK_END
_MARK_END = "\ue001"
_PAGE = "\ue002"      # page-break sentinel: _PAGE + number + _PAGE_END
_PAGE_END = "\ue003"
SENTINEL_RE = re.compile("[\ue000\ue002](\\d+)[\ue001\ue003]")

# Small capitals a PDF split after the first letter ("F ED. R. C IV. P. 8(a)(2)", "L A. R EV. S TAT. § 9:2800",
# "5A W RIGHT & MILLER"): only these citation words are joined, so a heading's "A MOTION" stays as it is.
_SMALL_CAPS = {"FED.", "CIV.", "REV.", "STAT.", "EVID.", "PROC.", "ANN.", "BANKR.", "APP.", "CRIM.", "CONST.", "WRIGHT",
               "CODE"}


def _small_caps(m) -> str:
    w = m.group(1) + m.group(2)
    return w if w in _SMALL_CAPS else m.group(0)


_REPORTER_AT_RE = re.compile(r"(?:U\.\s?S\.|F\.|S\.\s?Ct\.|So\.)")


def _em_dash(m) -> str:
    """Two en dashes or two hyphens between words, with or without spaces, for an em dash ("evidence ––that",
    "part--or any other statement-- that"); not a run of three or more, a blank for a page ("––– U.S. ––––",
    "––F. 4th––"), or a range."""
    t, a, b = m.string, m.start(), m.end()
    before, after = t[a - 1:a], t[b:b + 1]
    if before in ("–", "-") or after in ("–", "-") or not (before.islower() or before in "’”)") or \
            not (after.isalpha() or after in "“‘(") or _REPORTER_AT_RE.match(t, b):
        return m.group(0)
    return "—"


def _wl_number(m) -> str:
    """"2016 WL 9412 669" -> "2016 WL 9412669": a Westlaw number the PDF split, joined when the parts make six to
    eight digits and the first part is not already a whole number of seven or more."""
    a, b = m.group(2), m.group(3)
    return m.group(1) + b if 6 <= len(a) + len(b) <= 8 else m.group(0)


def _volume(m) -> str:
    """"55 0 U.S." -> "550 U.S.", "8 06 F.2d" -> "806 F.2d": a volume the PDF split, joined when it makes four digits at
    most."""
    return m.group(1) + m.group(2) if len(m.group(1)) + len(m.group(2)) <= 4 else m.group(0)


def _wl_year(m) -> str:
    """"No. 22-5410, WL 8283602, at *2 (E.D. La. Nov. 30, 2023)" -> "No. 22-5410, 2023 WL 8283602, at *2 (...)": a Westlaw
    number the ruling gives without its year takes the year of the citation's own date."""
    return m.group(1) + m.group(3) + " WL " + m.group(2)


def _split_range(m) -> str:
    """"556 U.S. 662, 67 7–78" -> "662, 677–78" and "466 U.S. at 41 4-16" -> "at 414-16": a pin range whose first number
    the PDF split, joined when the range runs upward and, after a first page, begins on it or within 600 pages."""
    first, a, rest = m.group(2), m.group(3), m.group(4)
    b, c = re.split(r"[-–]", rest)
    start = a + b
    if len(start) > 4 or len(c) > len(start) or int(start[:len(start) - len(c)] + c) <= int(start):
        return m.group(0)
    if first and not int(first) <= int(start) <= int(first) + 600:
        return m.group(0)
    return m.group(1) + start + rest[len(b):]


# Each repair is (pattern, replacement, trigger): it runs only when one of the trigger strings is in the text.
# The text's spaces are normalized to single spaces first, so a pattern can begin with its literal space (a search
# that starts with a literal or a rare character class skips through the text in C; one that starts with a
# lookbehind or \b tries every position).
_REPAIRS = [
    # "(quoting 11 WRIGHT AND MILLER'S FEDERAL PRACTICE & PROCEDURE § 2803 (2d ed.)., aff'd sub nom.": the parenthetical's
    # closing mark typed as a period
    (re.compile(r"(\(\d+[a-z]{1,2} ed\.\))\.,(?= (?:aff|rev|cert|vacated|overruled|abrogated))"), r"\1),", ("ed.).,",)),
    # "this rule “as sign[s] to the trial judge the task" (Daubert's "assign", split by the extraction)
    (re.compile(r"as sign\[s\] to the trial judge"), "assign[s] to the trial judge", ("as sign[s]",)),
    (re.compile(r" (?=[,;:!?])(?<=[A-Za-z0-9.)\]”’\"'%] )"), "", (" ,", " ;", " :", " !", " ?")),      # "Iqbal ," -> "Iqbal,"
    (re.compile(r" \.(?! ?\.)(?<=[A-Za-z0-9)\]”’\"'%] \.)"), ".", (" .",)),                          # "alleged .”" -> "alleged.”" (not ". . .")
    (re.compile(r" (?=[)\]](?!\w))(?<=[A-Za-z0-9.,;:!?)\]] )"), "", (' )', ' ]')),                    # "Cir. 2016 )" -> "2016)"
    (re.compile(r" (?=”)(?<=[A-Za-z0-9.,;:!?)\]’] )"), "", (' ”',)),                                  # "case .”" -> "case.”"
    (re.compile(r" ’(?=”|\s|$)(?<=[A-Za-z0-9.,;:!?)\]] ’)"), "’", (' ’',)),                            # "partiality. ’”"
    (re.compile(r"(?:^|(?<=; )|(?<=\()|(?<=\. ))([Ss]) ee\b"), r"\1ee", ('s ee', 'S ee')),               # "; s ee also" -> "; see also"
    (re.compile(r"([(\[“]) (?![\])])"), r"\1", ('( ', '[ ', '“ ')),                                    # "( 5th" -> "(5th" (not "revise[ ]")
    (re.compile(r"‘ (?=[A-Za-z\[])"), "‘", ('‘ ',)),                                                   # "‘ reasonable" -> "‘reasonable"
    (re.compile(r"(\d) ?([–—-]) ?(?=\d)"), r"\1\2", (' –', '– ', ' —', '— ', ' -', '- ')),             # "599– 600" -> "599–600"
    (re.compile(r" -(?=[A-Za-z])(?<=[A-Za-z] -)"), "-", (' -',)),                                       # "T -Mobile" -> "T-Mobile"
    (re.compile(r" /(?=[A-Za-z])(?<=[A-Za-z] /)"), "/", (' /',)),                                       # "Daubert /Rule" -> "Daubert/Rule"
    (re.compile(r" (?=\[[.,;:]\])(?<=[A-Za-z0-9)”’] )"), "", (' [.]', ' [,]', ' [;]', ' [:]')),             # "office [.]”" -> "office[.]”"
    (re.compile(r"- (?!(?:and|or|to|nor|through)\b)(?=[A-Za-z])(?<=[A-Za-z]- )"), "-", ('- ',)),         # "Third- Party" (not "pre- and")
    (re.compile(r"(\d) (st|nd|rd|th|d)\b"), r"\1\2", (' st', ' nd', ' rd', ' th', ' d')),                # "5 th Cir." -> "5th Cir."
    (re.compile(r" \.(?=[A-Z])(?<=(?<![A-Za-z0-9_])[A-Z] \.)"), ".", (' .',)),                          # "P .L.C." -> "P.L.C."
    (re.compile(r" \* (?=\d)(?<=\bat \* )"), " *", (' * ',)),                                           # "at * 2" -> "at *2"
    (re.compile(r"’ s\b(?<=[A-Za-z]’ s)"), "’s", ('’ s',)),                                              # "Plaintiff’ s" -> "Plaintiff’s"
    (re.compile(r" ’s\b(?<=[A-Za-z] ’s)"), "’s", (' ’s',)),                                              # "Kenner ’s" -> "Kenner’s"
    (re.compile(r" 's\b(?<=[A-Za-z] 's)"), "'s", (" 's",)),
    (re.compile(r" ’(?=(?:l|s|n|t|d|r|x|ll|re|ve|ns)\b)(?<=[A-Za-z] ’)"), "’", (' ’',)),                 # "Nat ’l", "App ’x" -> "Nat’l", "App’x"
    (re.compile(r"’ (?=(?:t|l|x|n|ns)\b)(?<=[A-Za-z]’ )"), "’", ('’ ',)),                                  # "Dep’ t", "Int’ l" -> "Dep’t", "Int’l"
    (re.compile(r"' (?=(?:t|l|x|n|ns)\b)(?<=[A-Za-z]' )"), "'", ("' ",)),                                  # "Dep' t" -> "Dep't"
    (re.compile(r"Cir\.(?=\d)(?<=\bCir\.)"), "Cir. ", ('Cir.',)),                                        # "Cir.2001" -> "Cir. 2001"
    (re.compile(r"\b(U\.\s?S\.|F\.\s?(?:[234]d|4th)|S\.\s?Ct\.|So\.\s?[23]d|F\.\s?Supp\.(?:\s?[23]d)?|F\.\s?App['’]x)"
                r"at(?=\s\*?\d)"), r"\1 at", (".at", "dat ", "4that ", "xat ")),          # "F.3dat 240" -> "F.3d at 240"
    (re.compile(r"\bF\. ?(2d|3d|4th)\b"), r"F.\1", ('F. ',)),                              # "F. 4th" -> "F.4th"
    (re.compile(r"(?:(?<=\d)|(?<=\(\w\))|(?<=\(\w\w\))|(?<=\([ivx]{3}\))|(?<=\([ivx]{4}\))) \((?=(?:[a-zA-Z]|\d{1,2}|[ivx]{1,4})\))"),
     "(", (" (",)),             # "12 (b)(6)", "(b) (6)" -> "12(b)(6)"; not "(taken as true) (3)", the next element
    (re.compile(r"(?<!\d)(\d{1,3}) (\d{1,2})(?= (?:U\.S\.|F\.|S\. ?Ct\.|So\. ?[23]d|L\. ?Ed\.))"), _volume,
     (" U.S.", " F.", " S.", " So.", " L.")),                                                           # "55 0 U.S." -> "550 U.S."
    (re.compile(r" —(?=[A-Za-z])(?<=[A-Za-z] —)"), "—", (' —',)),                                       # "below —suffering" -> "below—suffering"
    (re.compile(r"— (?=[A-Za-z])(?<=[A-Za-z]— )"), "—", ('— ',)),
    (re.compile(r" ?(?:––|--) ?"), lambda m: _em_dash(m), ('––', '--')),                             # "evidence ––that" -> "evidence—that"
    (re.compile(r"(?<=[a-z])-(?=(?:that|which|whom|whose)\b)"), "—", ("-that", "-which", "-whom", "-whose")),  # "affidavit-that"
    (re.compile(r" {2,}"), " ", ('  ',)),
    (re.compile(r"(?<![A-Za-z.])([FCRSEPABW]) (ED\.|IV\.|EV\.|TAT\.|VID\.|ROC\.|NN\.|ANKR\.|PP\.|RIM\.|ONST\.|RIGHT\b|ODE\b)"),
     _small_caps, (" ED.", " IV.", " EV.", " TAT.", " VID.", " ROC.", " NN.", " ANKR.", " PP.", " RIM.", " ONST.", " RIGHT",
                   " ODE")),                                                                          # "F ED. R." -> "FED. R."
    (re.compile(r"(?<![A-Za-z.])L A\.(?= (?:CODE|CIV|REV|STAT|R\.|C\.C|ADMIN|CONST))"), "LA.", ("L A.",)),  # "L A. CODE" -> "LA. CODE"
    (re.compile(r"§ (?=§)"), "§", ("§ §",)),                                                              # "§ § 1441(a) and 1332" -> "§§ 1441(a) and 1332"
    (re.compile(r"(?<![A-Za-z.])FED (?=R\. ?(?:CIV|EVID|APP|CRIM|BANKR)\.)"), "FED. ", ("FED R.",)),      # "FED R. CIV. P. 23" -> "FED. R. CIV. P. 23"
    (re.compile(r"\. (?=Cir\.)(?<=\d(?:st|nd|rd|th)\. )"), " ", ("st. Cir.", "nd. Cir.", "rd. Cir.", "th. Cir.")),  # "(5th. Cir. 2006)" -> "(5th Cir. 2006)"
    # a dash the text layer gives as the letter B, in a pin range: "529 U.S. 362, 405B06 (2000)" -> "405–06"
    (re.compile(r"B(?=\d{2,3}[ ,;.)])(?:(?<=, \d\dB)|(?<=, \d{3}B)|(?<=, \d{4}B))"), "–", tuple("B%d" % d for d in range(10))),
    (re.compile(r"\)(?=[a-z]{3,}\b)(?<=\(\d\))"), ") ", (")",)),                                      # "(3)fraud" -> "(3) fraud"
    (re.compile(r"§(?= ?\d)(?<=[a-z]{2}§)"), " §", ("§",)),                                             # "that§ 1334(c)(1)" -> "that § 1334(c)(1)"
    (re.compile(r"“’(?=[\[A-Za-z])"), "“‘", ("“’",)),                                                  # "(“’[R]easonable’ does not" -> "(“‘[R]easonable’"
    (re.compile(r"(, )WL (\d{5,8})(?=(?:,? ?at ?\*? ?\d{1,4}(?:[-–]\*?\d{1,4})?| ?\* ?\d{1,4}(?:[-–]\d{1,4})?)? ?"
                r"\((?:[A-Z0-9][A-Za-z.]{0,7} ?){1,4}(?:[A-Z][a-z]{2,8}\.? \d{1,2}, )?((?:19|20)\d\d)\))"), _wl_year, (", WL ",)),
    (re.compile(r"(\d ?nn?\.) ?l(?=[ ,;.)])"), r"\g<1>1", ("n.l", "n. l")),                              # "328 n.l (5th Cir. 2004)" -> "328 n.1"
    # a period after a reporter's series: "957 F. Supp. 2d. 784" -> "957 F. Supp. 2d 784"
    (re.compile(r"((?:F\.|Supp\. ?|So\. ?|P\.|A\.|S\.W\.|N\.W\.|S\.E\.|N\.E\.|Cal\. ?)(?:[23]d|4th))\.(?= \d{1,4}\b)"), r"\1", ("2d. ", "3d. ", "4th. ")),
    # a pin range the PDF split, after a reporter's first page or its "at": "556 U.S. 662, 67 7–78 (2009)" -> "677–78",
    # "466 U.S. at 41 4-16" -> "414-16" (a range only: the citation reader joins a single page, SPLIT_PIN_RE)
    (re.compile(r"((?:\dd|\.|’x) (\d{1,5}), )(\d{1,3}) (\d{1,2}[-–]\d{1,3})(?=[ .;,)]|$)"), _split_range, (", ",)),
    (re.compile(r"((?:\dd|\.|’x) at )()(\d{1,3}) (\d{1,2}[-–]\d{1,3})(?=[ .;,)]|$)"), _split_range, (" at ",)),
    (re.compile(r"(at \*\d{1,4})[-–] ?(?=\()"), r"\1 ", ("at *",)),                                  # "at *3-(E.D. La. Aug. 11, 2020)" -> "at *3 (E.D. La. ...)"
    (re.compile(r"(?<!\d)((?:19|20)\d\d WL (\d{2,6})) (\d{1,6})(?!\w)"), _wl_number, (" WL ",)),          # "2016 WL 9412 669"
]

# (a space may come before the mark after a sentence's end: "plausible on its face. @ Id.")
_WP_CLOSE = re.compile(r"(?<=[^\s@])@(?=[\s.,;:)\]”’]|$)|(?<=[.,;:!?]) @(?=\s|$)")
_WP_OPEN = re.compile(r"(?<![A-Za-z0-9])A(?=\[|[A-Za-z]{2,}|A\s)")
_WP_APOS = re.compile(r"(?<=[A-Za-z])=(?=[A-Za-z])")


def _wordperfect(t: str, words: _Words) -> str:
    """Quotation marks a WordPerfect conversion turned into letters: “ -> A, ” -> @, ’ -> = ("to Astate a claim ...
    face.@", "plaintiff=s"). Read only in a paragraph that holds the @ artifact."""
    if "@" not in t and "=" not in t:
        return t
    if "=" in t:
        t = _WP_APOS.sub("’", t)
    if not _WP_CLOSE.search(t):
        return t
    t = _WP_CLOSE.sub("”", t)

    def opener(m):
        rest = t[m.end(): m.end() + 30]
        if rest.startswith("["):
            return "“"
        w = WORD_RE.match(rest).group(0)
        if w[0] == "A" or (words.get(w) > 5 * max(1, words.get("a" + w))):
            return "“"
        return "A"
    return _WP_OPEN.sub(opener, t)


def clean_text(t: str) -> str:
    """The spacing repairs, on one paragraph's joined text: runs of spaces (any kind) become one space, then each
    repair whose trigger is in the text runs."""
    if not t.isascii() or "  " in t or "\t" in t or "\n" in t:
        t = " ".join(t.split())
    for rx, rep, trig in _REPAIRS:
        for k in trig:
            if k in t:
                break
        else:
            continue
        t = rx.sub(rep, t)
    t = t.strip()
    if t.endswith(" Id") and _BARE_ID_END_RE.search(t):
        t += "."              # the paragraph's last citation, whose period the PDF lost before a heading
    return t


# ------------------------------------------------------------------------------------------------ headings

LABEL_RE = re.compile(r"^((?:[IVXL]{1,6}|[A-Z]|\d{1,2}) ?[.)]|(?:[a-z]|[ivx]{1,5})[.)]|\((?:[A-Za-z]|\d{1,2}|[ivx]{1,5})\))"
                      r"(?:\s+|(?<=\d\.)(?=[A-Z])|(?<=[IVXL]\.)(?=[A-Z]{3}))(\S.*)$")
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12,
         "XIII": 13, "XIV": 14, "XV": 15, "XVI": 16, "XVII": 17, "XVIII": 18, "XIX": 19, "XX": 20}
SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of", "on", "or", "the", "to", "under", "v.",
               "vs.", "with", "within", "upon", "over", "per", "via", "de", "du", "la", "versus", "is", "not", "be", "its",
               "that", "his", "her", "their", "whether", "has", "are", "was", "were", "this", "if", "but", "nor", "so",
               "than", "after", "before", "against", "between", "without", "about", "because", "through", "during", "out"}
NOT_HEAD_RE = re.compile(
    r"\bv\.\s|\bCir\.|\bU\.S\.C\b|\bF\.\s?(?:2d|3d|4th|Supp)|\bS\.\s?Ct\b|\bWL\b|\bSo\.\s?[23]d|\(\d{4}\)|\bFed\.\s?R\.|"
    r"R\.\s?Docs?\b|Rec\.\s?Docs?\b|\bECF\b|\bCiv\.\s?P\.|\bINTERROGATORY\b|\bId\.|^\(|^See\b|^Cf\.|IT\s+IS\s+(?:FURTHER\s+)?ORDERED|SO\s+ORDERED|"
    r"(?:DISTRICT|MAGISTRATE)\s+JUDGE(?![’']S\b)|(?:District|Magistrate)\s+Judge(?![’']s\b)|^New\s+Orleans|\bday\s+of\b|^_{3,}|"
    r"^[*\s]+$|\bDISMISSED\b|\bGRANTED\b|\bDENIED\b|WITH(?:OUT)?\s+PREJUDICE|\bMOOT\b|^(?:January|February|March|April|May|"
    r"June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\.?$|\bet\s+al\b|^Page\s+\d|"
    r"^(?:UNITED\s+STATES\s+DISTRICT\s+COURT|EASTERN\s+DISTRICT\s+OF\s+LOUISIANA)$|\bL\.L\.C\b|\bInc\.|\bLLC\b|"
    r"^(?:VERSUS|CIVIL\s+ACTION)\b|^\d+\s+[A-Z]|^(?:(?:Pending|Presently|Now|Currently)\s+)?[Bb]efore\s+the\s+Court\b|"
    r"\bthe\s+Court\s+(?:is|are|has|will|must|finds|grants|denies)\b|^(?:This|The)\s+(?:matter|case|motion|action)\s+"
    r"(?:is|comes|came|arises)\b|\b(?:19|20)\d\d\)|\b[A-Z][a-z]+,\s+(?:C\.\s?)?J\.\)|^(?:La|Tex|Miss|Cal|Fla|Ala|Ga)\.\s|"
    r"\b(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.\s+\d{1,2},\s+\d{4}")
SIGN_RE = re.compile(r"(?:UNITED\s+STATES|U\.S\.|SENIOR|CHIEF)\s+(?:DISTRICT|MAGISTRATE)\s+JUDGE|United\s+States\s+(?:District|"
                     r"Magistrate)\s+Judge|^\s*(?:SENIOR\s+|CHIEF\s+)?(?:(?:DISTRICT|MAGISTRATE)\s+)?JUDGE\s*$|^\s*_{4,}\s*$")
# the lines under the judge's title ("CHIEF JUDGE" / "UNITED STATES DISTRICT COURT")
_SIGN_TAIL_RE = re.compile(r"^\s*(?:UNITED\s+STATES\s+DISTRICT\s+(?:COURT|JUDGE)|EASTERN\s+DISTRICT\s+OF\s+LOUISIANA)\s*$")
STARTS_NEW_RE = re.compile(r"^\s*(?:[A-Z“\"‘\[§]|\d+\s+U\.S\.C|(?:[IVXL]{1,6}|[A-Z]|\d{1,2}|[a-z]|[ivx]{1,5})[.)]\s|"
                           r"\d{1,2}\.(?=[A-Z])|[IVXL]{1,6}\.(?=[A-Z]{3}))")
# a sentence closed by a record cite in parentheses ("... filed the present Motion to Remand. (Rec. Doc. 7)")
_PAREN_END_RE = re.compile(r"[.?!][”’\"']?\s*\([^()]{1,80}\)\s*$")
RULE_TOKEN_RE = re.compile(r"^(?:\(?\d{1,3}(?:\([a-zA-Z0-9]{1,4}\))*\)?[:,.]?|§+|\(?[A-Z]{2,8}\)?[:,.]?|\d{4}[:,.]?|[a-z]\)|"
                           r"\d+\([a-z]\)(?:\(\d+\))?(?:\([A-Za-z]+\))?[:,.]?)$")


_NON_ALPHA = re.compile(r"[^A-Za-z]+")


def _squash(s: str) -> str:
    return _NON_ALPHA.sub("", s).upper()


def _title_case(text: str) -> bool:
    words = text.split()
    sig = 0
    for i, w in enumerate(words):
        core = w.strip("“”\"'‘’(),:;.&")
        if not core:
            continue
        lw = core.lower()
        if lw in SMALL_WORDS and i > 0:
            continue
        if core[0].isdigit() or core[0] in "§(":
            if RULE_TOKEN_RE.match(core) or re.match(r"^\d", core):
                continue
            return False
        if not core[0].isupper():
            return False
        sig += 1
    return sig >= 1


_THREE_LETTERS = re.compile(r"[A-Za-z][^A-Za-z]*+[A-Za-z][^A-Za-z]*+[A-Za-z]")   # three letters anywhere (search)


_FED_RULE_HEAD_RE = re.compile(r"\bFed(?:eral|\.)\s?R(?:ules?|\.)\s?(?:of\s+)?Civ(?:il|\.)\s?(?:P(?:roc(?:edure|\.)?|\.)?)?\s?")
_STATUTE_HEAD_RE = re.compile(r"\d{1,2}\s?U\.S\.C\.?(?:\s?§§?\s?\d{1,5}[a-z]?(?:\([a-zA-Z0-9]{1,4}\)){0,4})?|"
                              r"La\.\s?R\.\s?S\.\s?(?:§\s?)?\d{1,2}:\d{1,5}(?:\.\d{1,3})?|"
                              r"La\.\s?(?:Civ\.\s?)?C(?:ode|\.)\s?(?:Civ\.\s?Proc\.\s?)?(?:Ann\.\s?)?arts?\.\s?\d{1,4}")
# a line ending on an abbreviation that never ends a heading ("Under 28 U.S.C." before "§ 1334(b).")
_ABBR_END_RE = re.compile(r"(?:U\.S\.C|R\.\s?S|\bv|\bCiv|\b[Aa]rt|\bNos?|\bAnn|\bStat|\bEvid|\bProc|\bCir|\bSupp)\.\s*$")


# a line cut inside a citation, after an abbreviation that never ends a sentence ("... (quoting Fed. R. Civ.")
_CITE_CUT_RE = re.compile(r"(?:U\.S\.C|R\.\s?S|\bv|\bvs|\bCiv|\bFed|\bNos?|\bAnn|\bStat|\bEvid|\bProc|\bCir|\bSupp|"
                          r"\b(?:Code|C\.\s?C)\s+[Aa]rts?|\b(?:FED|CIV|EVID|PROC|STAT|ANN)\s?)\.\s*$")   # "FED ." in small capitals


# a sentence closed by a footnote number left in the text ("... substantive law.”29")
_NOTE_END_RE = re.compile(r"(?:[A-Za-z)\]][.?!][”’\"]?|[A-Za-z.][”’\"]|\bat\s+\*?\d{1,5}\.|U\.\s?S\.\s?C\.?\s?§§?\s?\d{1,5}[a-z]?(?:\([a-zA-Z0-9]{1,4}\))*\.|"
                           r"\bRules?\s+\d{1,3}\.(?=\d{2,3}\s*$))\d{1,3}\s*$")
# the record cite a labeled heading may close with ("b. Defendant's Initial Motion to Dismiss (R. Doc. 7)")
_HEAD_RECORD_RE = re.compile(r"(?<!\s)\s*\((?:R\.|Rec\.|Record)\s?Docs?\.?\s*(?:Nos?\.\s*)?[\d][\d\-–, &and]*\)\s*$")


_BARE_ID_END_RE = re.compile(r"[.;)”]\s+Id\s*$")
_RULE_ONLY_HEAD_RE = re.compile(r"(?:Rule\s+)?\d{1,2}\s?(?:\([a-zA-Z0-9]{1,4}\)\s?){1,3}")


def _heading_of(s: str, prev: str | None, prev_head: bool, nxt: str | None, width: float):
    """(label, text, style) when this line is a heading, else None. style: 'lab' | 'caps' | 'title'."""
    s = s.strip()
    if not s or len(s) > 150:
        return None
    if len(s) > 75 and len(s) > 0.93 * width and s[3:].upper() != s[3:]:
        return None           # a full line in lower case is no heading (the tests below would say so too)
    prev_end = prev is None or prev_head or not prev.strip() or bool(END_SENT_RE.search(prev)) or \
        prev.rstrip().endswith(_MARK_END) or bool(_PAREN_END_RE.search(prev)) or bool(_NOTE_END_RE.search(prev))
    if not prev_end and _BARE_ID_END_RE.search(prev) and s.upper() == s and LABEL_RE.match(s):
        prev_end = True       # "... into a motion for summary judgment. Id" over "IV. ANALYSIS" (the PDF lost Id.'s period)
    if not prev_end or (prev and not prev_head and _CITE_CUT_RE.search(prev)):
        return None           # (a line that carries on a citation cut after "Civ." is no heading)
    nxt_s = (nxt or "").strip()
    next_new = not nxt_s or bool(STARTS_NEW_RE.match(nxt_s)) or nxt_s.startswith(_MARK)
    if not next_new:
        return None
    m = LABEL_RE.match(s)
    label, text = (m.group(1).replace(" ", ""), m.group(2).strip()) if m else ("", s)   # "IV . Analysis"
    if label and _RULE_ONLY_HEAD_RE.fullmatch(text):
        return label, text, "lab"     # "1. 12(b)(1)": a sub-heading that names the rule alone
    if not text or not _THREE_LETTERS.search(text) or SIGN_RE.search(s):
        return None
    if text.count(")") > text.count("("):
        return None           # the close of a citation ("P. 8(a)(2)) (alteration omitted).", "VII(R)).")
    if NOT_HEAD_RE.search(text) or (label and NOT_HEAD_RE.search(s)):
        # a labeled heading may name a rule or a statute by its citation ("A. Motion to Dismiss Pursuant to Fed. R.
        # Civ. P. 12(b)(1)", "B. The Court Has Subject-Matter Jurisdiction Under 28 U.S.C. § 1334(b).")
        if not label:
            return None
        rest = _HEAD_RECORD_RE.sub("", _STATUTE_HEAD_RE.sub(" ", _FED_RULE_HEAD_RE.sub(" ", text)))
        if not rest.strip() and not text.endswith("."):
            pass              # "II. 28 U.S.C. § 1292": the heading names the statute alone
        elif rest == text or NOT_HEAD_RE.search(rest) or (text.endswith(".") and not _title_case(rest.rstrip(". "))):
            return None
    if text[-1] in ",;" or text.endswith(("-", " and", " or", " the", " of", " to", " a")):
        return None
    caps = text.upper() == text
    if label:
        if label.startswith("(") and not caps and len(s) > 0.6 * width:
            return None
        if len(s) > 0.93 * width and not caps:
            return None
        first = text.lstrip("“\"‘'(")[:1]
        if not first or not (first.isupper() or first.isdigit() or first == "§"):
            return None
        if len(text.split()) > 22:
            return None
        return label, text, "lab"
    if caps:
        if len(text.split()) > 14 or len(text) > 110:
            return None
        if text.endswith(".") and len(text.split()) > 6:
            return None
        return "", text, "caps"
    if len(s) > 75 or len(text.split()) > 11 or text[-1] in ".?!" or not _title_case(text):
        return None
    if not text[0].isupper():
        return None
    return "", text, "title"


def _label_kind(label: str, last_letter: dict) -> str:
    core = label.strip("().")
    paren = label.startswith("(")
    pre = "(" if paren else ""
    if core in ROMAN:
        if core == "I" and last_letter.get(pre + "A") == "H":
            return pre + "A"
        if core == "V" and last_letter.get(pre + "A") == "U":
            return pre + "A"
        if core == "X" and last_letter.get(pre + "A") == "W":
            return pre + "A"
        if len(core) == 1 and core not in "IVX":
            return pre + "A"
        return pre + "R"
    if re.fullmatch(r"[A-Z]", core):
        return pre + "A"
    if core.isdigit():
        return pre + "1"
    if re.fullmatch(r"[ivx]{1,5}", core) and not (core in ("i", "v", "x") and last_letter.get(pre + "a") in ("h", "u", "w")):
        return pre + "i"
    return pre + "a"


# ------------------------------------------------------------------------------------------------ footnote markers

# Words that take a number after them, so "Rule 12", "at 5", "No. 3", "July 31" are never footnote markers.
# abbreviations that take a number after their period ("Doc. 37", "pp. 2", "art. 2315")
NUM_ABBR = {"no", "nos", "doc", "docs", "pp", "p", "sec", "secs", "art", "arts", "ch", "para", "ex", "fn", "n", "nn", "vol",
            "rec", "dkt", "ecf", "jan", "feb", "mar", "apr", "aug", "sept", "sep", "oct", "nov", "dec", "id", "cir", "app",
            "par", "pt", "pts", "cl", "subd", "ord", "gen", "op", "tr", "dep", "decl", "aff", "exh", "fig", "tbl"}
NUM_WORDS = {
    "rule", "rules", "at", "no", "nos", "doc", "docs", "page", "pages", "pp", "p", "section", "sections", "sec", "secs", "art",
    "arts", "article", "articles", "title", "titles", "count", "counts", "chapter", "ch", "paragraph", "paragraphs", "para",
    "exhibit", "exhibits", "ex", "amendment", "step", "steps", "prong", "prongs", "factor", "factors", "phase", "day", "days",
    "year", "years", "month", "months", "week", "weeks", "hour", "hours", "percent", "number", "tier", "level", "class",
    "category", "item", "items", "element", "elements", "question", "questions", "issue", "issues", "footnote", "footnotes",
    "n", "fn", "note", "notes", "volume", "vol", "part", "parts", "appendix", "schedule", "attachment", "january",
    "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "jan",
    "feb", "mar", "apr", "aug", "sept", "sep", "oct", "nov", "dec", "id", "lot", "lots", "unit", "units", "room", "suite",
    "box", "route", "highway", "interstate", "group", "groups", "parcel", "tract", "block", "square", "mile", "miles", "dkt",
    "ecf", "rec", "record", "code", "zone", "version", "plan", "option", "stage", "round", "series", "type", "types",
    "grade", "precinct", "ward", "floor", "pier", "dock", "berth", "well", "wells", "about", "approximately", "over",
    "under", "least", "than", "of", "to", "by", "with", "within", "from", "between", "after", "before", "since", "until",
    "the", "a", "an", "these", "those", "each", "every", "all", "only", "first", "last", "next", "and", "or", "nearly",
    "almost", "some", "another", "other", "were", "was", "are", "is", "be", "been", "had", "has", "have",
}
REPORTER_NEXT_RE = re.compile(r"^\s*(?:U\.\s?S\.|F\.|S\.\s?Ct\.|So\.|L\.\s?Ed\.|B\.R\.|F\.R\.D\.|Fed\.(?!\s?R\.)|WL\b|La\.|Cal\.|N\.E\.|N\.W\.|"
                              r"S\.E\.|S\.W\.|A\.\d|P\.\d|percent|%|days?\b|years?\b|months?\b|hours?\b|weeks?\b|minutes?\b|"
                              r"(?:st|nd|rd|th)\b|U\.S\.C|C\.F\.R|Stat\.|feet|ft\.|miles?\b|dollars?\b|cents?\b|times\b|"
                              r"am\b|pm\b|a\.m\.|p\.m\.)")
_PREV_WORD_RE = re.compile(r"(?<![A-Za-z])([A-Za-z]++)\.?\s*$")
_RANGE_NEXT_RE = re.compile(r"^[-–—]\s?\d")
_MARK_CACHE: dict = {}
_NUM_DOT_END = re.compile(r"(\d+)\.$")
# a rule's number at a sentence's end ("the requirements of Rule 23.50"): a marker of two or more digits after it is a
# footnote's (no rule is numbered 23.50)
_RULE_DOT_END = re.compile(r"\bRules?\s+\d{1,3}\.$")
# a pin cite or a section of the U.S. Code before the period ("at *2.8", "at 480.12", "28 U.S.C. § 1333.12"): the
# number after the period is a marker
_PIN_DOT_END = re.compile(r"(?:\bat\s+\*?\d{1,5}(?:[-–]\*?\d{1,5})?|U\.\s?S\.\s?C\.?\s?§§?\s?\d{1,5}[a-z]?(?:\([a-zA-Z0-9]{1,4}\))*)\.$")
_SEC_TAIL = re.compile(r"[:§]\s*\d*$")
_NOTE_PIN_END = re.compile(r"\d\s?nn?\.\s?$")
# a number a bracket supplies ("within [twenty-eight]30 days of the rendition of judgment"): the digits set against the
# bracket are the marker, whatever follows them
_BRACKET_NUM_END = re.compile(r"\[(?:\d{1,4}|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|ten|eleven|twelve|thirteen|"
                              r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|one|two|three|four|five|six|seven|eight|nine)"
                              r"(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?)\]$", re.I)
# a Louisiana statute or code article takes no volume ("the McCarran-Ferguson Act,17 La. R.S. 22:868 is not preempted",
# "the law.37 La. R.S. 9:2800.6"): a number set against the word or the punctuation before it is a marker
_NO_VOLUME_NEXT = re.compile(r"^ ?La\. ?(?:R\. ?S\.|Rev\. ?Stat\.|Civ\. ?Code|Code ?Civ\.|C\. ?C\.)")


def _marker_rx(n: int):
    rx = _MARK_CACHE.get(n)
    if rx is None:
        # the number, not inside a longer number, after a letter or closing punctuation (glued, or after one space)
        # (the pattern begins with the number itself, so a search skips to each occurrence of it)
        d = str(n)
        rx = re.compile(d + r"(?![\d])(?<!\d" + d + r")(?:(?<=[A-Za-z.,;:’”\"')\]—–-]" + d + r")|"
                        r"(?<=[A-Za-z.,;:’”\"')\]—–-] " + d + r"))(?=[\s,.;:)\]”’\"—–-]|$)")
        _MARK_CACHE[n] = rx
    return rx


def _find_marker(text: str, n: int, start: int):
    """(begin, end) of footnote marker n in text at or after start, else None. begin includes the space before a
    spaced marker. A spaced number right after a word ("Rule of Civil Procedure 16, a scheduling order") gives way to
    the same number set against closing punctuation within the next 500 characters ("consent.”16")."""
    got = _find_marker_from(text, n, start)
    if got and text[got[0]:got[0] + 1] == " " and text[got[0] - 1: got[0]].isalpha():
        again = _find_marker_from(text, n, got[1], tight=True)
        if again and again[0] - got[1] <= 500:
            return again
    return got


def _find_marker_from(text: str, n: int, start: int, tight: bool = False):
    rx = _marker_rx(n)
    for m in rx.finditer(text, start):
        if tight and text[m.start() - 1: m.start()] not in (".", "”", "’", '"', ")", "]", ",", ";", ":"):
            continue
        b, e = m.start(), m.end()
        before = text[max(0, b - 30): b]
        spaced = before.endswith(" ")
        after = text[e: e + 16]
        if _RANGE_NEXT_RE.match(after):
            continue
        if REPORTER_NEXT_RE.match(after) and not (not spaced and (_BRACKET_NUM_END.search(before) or _NO_VOLUME_NEXT.match(after))):
            continue
        # a footnote of the page cited ("372 F.3d 326, 328 n.1 (5th Cir. 2004)", "at *1 n.1") is no marker: the "1"
        # had been cut from the citation, and the ruling's own marker 1 stayed in its sentence ("§ 9).1 Arbitration")
        if _NOTE_PIN_END.search(before):
            continue
        if spaced:
            tail = before[:-1]
            if tail.endswith(("§", "¶", "$", "#")):
                continue
            # a number before the space is not a word end ("Document 12 13")
            if tail[-1:].isdigit():
                continue
            # a word that takes a number ("at 2", "pp. 2", "Doc. 37") is followed by the number, not a marker
            if tail[-1:].isalpha() or (tail.endswith(".") and tail[-2:-1].isalpha()):
                pw = _PREV_WORD_RE.search(tail)
                # after a period only an abbreviation takes the number ("Doc. 37", "pp. 2"); "of amendment. 130 An"
                # is a sentence end and a marker
                if pw and pw.group(1).lower() in (NUM_WORDS if tail[-1:].isalpha() else NUM_ABBR):
                    continue
            b -= 1
        else:
            if before.endswith("."):
                # "2025.2" (a year, then the marker) is a marker; "7.5" and "9:2800.6" are numbers
                m2 = _NUM_DOT_END.search(before) if before[-2:-1].isdigit() else None
                if m2:
                    num = m2.group(1)
                    if not (len(num) == 4 and num[:2] in ("19", "20") and not _SEC_TAIL.search(before[: -len(num) - 1])) and \
                            not _PIN_DOT_END.search(before) and not (n >= 10 and _RULE_DOT_END.search(before)):
                        continue
            if before.endswith(("-", "–", "—")) and before[-2:-1].isdigit():
                continue
        return b, e
    return None


# ------------------------------------------------------------------------------------------------ read_doc


def _stamps_head_pages(t: str) -> bool:
    """Does each CM/ECF stamp open its page rather than close it? Some PDFs put the stamp's text first: the text
    begins with "Case 2:25-cv-01260 ... Page 1 of 2" and the last page's text follows the last stamp."""
    first = STAMP_RE.search(t)
    if not first or t[:first.start()].strip():
        return False
    last = first
    for last in STAMP_RE.finditer(t, first.end()):
        pass
    return len("".join(t[last.end():].split())) > 100


def _pages(raw: str):
    """[(page number, [lines])] in order; the page number from the stamp that closes the page, or from the stamp that
    opens it when the stamps head the pages."""
    t = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "").replace("\f", "\n")
    head = _stamps_head_pages(t)
    t = STAMP_RE.sub(lambda m: "\n\f" + m.group(1) + "\n", t)
    pages = []
    cur: list = []
    last = 0
    for line in t.split("\n"):
        if line.startswith("\f"):
            try:
                n = int(line[1:])
            except ValueError:
                n = last + 1
            if head:
                if last or any(x.strip() for x in cur):
                    pages.append((last or 1, cur))
                last = n
                cur = []
                continue
            pages.append((n, cur))
            last = n
            cur = []
        else:
            line = line.rstrip()
            if "  " in line and _LETTER_RUN.search(line):
                line = _LETTER_RUN.sub(_unspace, line)
            cur.append(line)
    if any(x.strip() for x in cur):
        pages.append((last if head else last + 1, cur))
    return pages


# A letter-spaced run, as some PDFs justify a line: one space between letters, two between words
# ("p r o v i d e s ,  i n  r e l e v a n t").
_LETTER_RUN = re.compile(r"(?<!\S)\S(?: {1,2}\S){7,}(?!\S)")


def _unspace(m) -> str:
    seg = m.group(0)
    if "  " not in seg or sum(ch.isalpha() for ch in seg) < 6:
        return seg
    return seg.replace("  ", "\x00").replace(" ", "").replace("\x00", " ")


def _strip_header(lines: list, page: int) -> list:
    i, j = 0, len(lines)
    while i < j and not lines[i].strip():
        i += 1
    if i < j:
        m = PAGE_NUM_RE.match(lines[i])
        if m and page - 3 <= int(m.group(1)) <= page + 1:
            i += 1
    while i < j and not lines[i].strip():
        i += 1
    while j > i and not lines[j - 1].strip():
        j -= 1
    if j > i:
        m = PAGE_NUM_RE.match(lines[j - 1])
        if m and page - 3 <= int(m.group(1)) <= page + 1:
            j -= 1
    return lines[i:j]


_DROP_CAP_RE = re.compile(r"^\s*[A-Z]{1,3}\s*$")


def _join_drop_caps(lines: list) -> list:
    """Page 1's caption printed with drop capitals, a word's first letters on a line of their own ("D" / "ENISE
    EDWARDS", "VER" / "SUS", "O" / "RDER AND REASONS"), joined back."""
    out: list = []
    i = 0
    while i < len(lines):
        l = lines[i]
        if i < 40 and i + 1 < len(lines) and _DROP_CAP_RE.match(l) and lines[i + 1][:1].isupper() and \
                lines[i + 1].split(" ", 1)[0].isupper():
            out.append(l.strip() + lines[i + 1].lstrip())
            i += 2
            continue
        out.append(l)
        i += 1
    return out


_LONE_INITIAL_RE = re.compile(r"^(\s*(?:(?:[A-Z]|[IVX]{1,4}|\d{1,2}|[a-z]{1,2})[.)]\s+)?)([A-Z])\s*$")
_LOWER_START_RE = re.compile(r"(?<!\s)\s*([a-z]+)")       # (the lookbehind keeps a search linear on a run of spaces)


def _join_split_initials(lines: list, words: "_Words") -> list:
    """A word's capital first letter printed on a line of its own, the rest of the word opening the next line ("B. F"
    / "ederal Rule of Civil Procedure 41(b) Standard ...", "I. B" / "ackground", "N" / "ew Orleans"), joined back when
    the joined word is the likelier reading ("A" / "motion to dismiss" and "Exhibit" / "B" / "and" stay)."""
    out: list = []
    i = 0
    while i < len(lines):
        l = lines[i]
        m = _LONE_INITIAL_RE.match(l) if i + 1 < len(lines) else None
        f = _LOWER_START_RE.match(lines[i + 1]) if m else None
        if f:
            letter, rest = m.group(2), f.group(1)
            fj, fb = words.get(letter + rest), words.get(rest)
            if (fj > fb) if letter in "AI" else (fj >= 20 and 20 * fj >= fb):
                out.append(m.group(1) + letter + lines[i + 1].lstrip())
                i += 2
                continue
        out.append(l)
        i += 1
    return out


_CAPS_HEAD_LINE_RE = re.compile(r"^\s*(?:[IVX]{1,5}\.\s+|[A-Z]\.\s+)?[A-Z][A-Z ,&'’-]{0,60}?([A-Z]{2,})\s*$")
_CAPS_TAIL_RE = re.compile(r"^\s*([A-Z]{1,5})\s*$")


def _join_split_caps(lines: list, words: "_Words") -> list:
    """A heading in capitals whose last word runs onto a line of its own ("LEGAL STANDA" / "RD"), joined back when the
    joined word is the likelier reading ("LEGAL STANDARD")."""
    out: list = []
    i = 0
    while i < len(lines):
        l = lines[i]
        m = _CAPS_HEAD_LINE_RE.match(l) if i + 1 < len(lines) else None
        t = _CAPS_TAIL_RE.match(lines[i + 1]) if m else None
        if t:
            fj, fb = words.get(m.group(1) + t.group(1)), words.get(m.group(1))
            if fj >= 20 and fj >= 20 * fb:
                out.append(l.rstrip() + t.group(1))
                i += 2
                continue
        out.append(l)
        i += 1
    return out


_ET_AL_RE = re.compile(r"\bet\s+al\.?|\bd/b/a\b")


def _caps_line(line: str) -> bool:
    """A caption line in capitals ("DA JOSEPH CONNICK SR., et al." counts: "et al." is written in lower case)."""
    s = _ET_AL_RE.sub("", line.strip()) if "et al" in line or "d/b/a" in line else line.strip()
    return s.upper() == s


def _caption(lines: list):
    """(caption line indices, title index or None, title text) on page 1."""
    title_i = None
    title = ""
    for i, l in enumerate(lines[:80]):
        sq = _squash(l)
        if sq in TITLE_WORDS or (TITLE_START_RE.match(sq) and l.strip().upper() == l.strip() and len(l.strip()) < 90):
            title_i = i
            title = l.strip()
            break
    cap: set = set()
    if title_i is not None:
        cap.update(range(title_i + 1))
        cap.discard(title_i)
    else:
        # no title line: the caption runs to the line after "VERSUS" block's last all-capitals line
        for i, l in enumerate(lines[:40]):
            if VERSUS_RE.match(l):
                k = i + 1
                while k < len(lines) and (not lines[k].strip() or _caps_line(lines[k]) or CAPTION_MARK_RE.search(lines[k])):
                    k += 1
                cap.update(range(k))
                break
    # a caption printed after page 1's footnotes (Judge Ashe's layout): VERSUS after the title
    start = (title_i + 1) if title_i is not None else 0
    for i in range(start, len(lines)):
        if VERSUS_RE.match(lines[i]) and lines[i].strip().upper() == lines[i].strip():
            a = i
            while a - 1 >= start and (not lines[a - 1].strip() or (lines[a - 1].strip().upper() == lines[a - 1].strip() and
                                                                   len(lines[a - 1].strip()) < 70)):
                a -= 1
            b = i + 1
            while b < len(lines) and (not lines[b].strip() or _caps_line(lines[b]) or CAPTION_MARK_RE.search(lines[b])):
                b += 1
            if b - a <= 30:
                cap.update(range(a, b))
            break
    return cap, title_i, title


# a footnote number run into the volume of the citation the footnote opens with ("1766 F.2d 179" for note 1)
_FN_GLUED_RE = re.compile(r"\d{1,4}\s+(?:U\.\s?S\.|F\.|S\.\s?Ct\.|So\.|L\.\s?Ed\.|B\.R\.|Fed\.\s?App)")


def _fn_text(line: str, n: int):
    """The text of footnote n when the line opens it, else None."""
    m = FN_LINE_RE.match(line)
    if m:
        return m.group(2) if int(m.group(1)) == n else None
    s = line.lstrip()
    d = str(n)
    if len(line) - len(s) <= 3 and s.startswith(d) and _FN_GLUED_RE.match(s, len(d)):
        return s[len(d):]
    return None


def _join_note_numbers(lines: list, expected: int, before: str = "") -> list:
    """Footnote numbers set on lines of their own ("2" over "   See Fed. R. Civ. P. 4(c)(3).") joined to the line of
    text under them, in sequence from the next footnote number (whose marker is above it, or in before, the end of the
    page before)."""
    d = str(expected)
    if not any(l.strip() == d for l in lines):
        return lines
    out = []
    n = expected
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == str(n) and len(line) - len(line.lstrip()) <= 2 and i + 1 < len(lines) and \
                lines[i + 1].strip() and lines[i + 1][:1] == " " and \
                (n > expected or _find_marker("\n".join(lines[:i]), n, 0) or (before and _find_marker(before, n, 0))):
            out.append(str(n) + " " + lines[i + 1].strip())
            n += 1
            i += 2
            continue
        out.append(line)
        i += 1
    return out


def _footnote_area(lines: list, expected: int):
    """(index where the page's footnotes begin, their first number): a line starting with the next footnote number
    whose marker is in the body above it, or that follows a blank line. When a footnote was missed earlier, a later
    number after a blank line resynchronizes the count. (None, expected) when the page has none."""
    for i in range(1, len(lines)):
        if _fn_text(lines[i], expected) is None:
            continue
        body = "\n".join(lines[:i])
        if not lines[i - 1].strip() or _find_marker(body, expected, 0):
            return i, expected
        # a run of numbered lines ("15 Rec. Doc. 87." / "16 Id.") whose numbers the body holds ("Local Rule 5.6.15")
        if str(expected) in body and str(expected + 1) in body:
            for k in range(i + 1, min(len(lines), i + 9)):
                m2 = FN_LINE_RE.match(lines[k])
                if m2 and int(m2.group(1)) == expected + 1:
                    return i, expected
    for i in range(1, len(lines)):
        m = FN_LINE_RE.match(lines[i])
        if not m:
            continue
        k = int(m.group(1))
        if expected < k <= expected + 12 and not lines[i - 1].strip():
            body = "\n".join(lines[:i])
            if _find_marker(body, k, 0):
                return i, k
    return None, expected


def _wide_tail(lines: list, end: int, note_w: list, body_w: list):
    """Where the rest of a footnote carried over from the page before begins in lines[:end] when no blank line sets it
    off: the run of lines at the bottom as long as footnote lines, which are set in smaller type than the body."""
    if len(note_w) < 4 or len(body_w) < 8:
        return None
    fw = sorted(note_w)[int(len(note_w) * 0.75)]
    bw = sorted(body_w)[int(len(body_w) * 0.75)]
    if fw < 1.12 * bw:
        return None
    thr = (fw + bw) / 2
    k = end - 1
    while k > 0 and not lines[k].strip():
        k -= 1
    bottom = k
    while k - 1 > 0 and len(lines[k - 1].strip()) > thr:
        k -= 1
    if k == bottom and len(lines[bottom].strip()) <= thr:
        return None          # the last line is a body line: the footnote ended on the page before
    if k <= 1 or len(lines[k - 1].strip()) > thr:
        return None
    return k


def _split_notes(lines: list, start: int, expected: int, body: str):
    """The footnotes in lines[start:], numbered from expected: [(number, [lines])]."""
    notes = []
    n = expected
    for i in range(start, len(lines)):
        line = lines[i]
        t = _fn_text(line, n)
        if t is not None and (n == expected or not lines[i - 1].strip() or _find_marker(body, n, 0) or
                              re.search(r"(?<!\d)" + str(n) + r"(?!\d)", body)):
            notes.append((n, [t]))
            n += 1
        elif notes:
            if line.strip():
                notes[-1][1].append(line.strip())
    return notes


def read_doc(raw: str) -> Doc:
    """An opinion's text as headings and paragraphs, footnotes apart. See the module docstring."""
    pages = _pages(raw)
    npages = max([p for p, _ in pages] + [0])
    body_lines: list = []           # (line, page)
    footnotes: dict = {}
    caption: list = []
    title = ""
    expected = 1
    open_note = None                 # number of the last footnote when it ran off the page unfinished
    note_w: list = []                # lengths of footnote lines and of body lines on pages with footnotes
    body_w: list = []
    prev_pg = None                   # (first, end) in body_lines of the page before
    initials = _Words(lambda: _counts(raw))
    for idx, (pno, lines) in enumerate(pages):
        lines = _join_split_caps(_join_split_initials(_strip_header(lines, pno), initials), initials)
        if idx == 0:
            lines = _join_drop_caps(lines)
            cap, title_i, title = _caption(lines)
            caption = [lines[i].strip() for i in sorted(cap) if lines[i].strip()]
            drop = set(cap)
            if title_i is not None:
                drop.add(title_i)
            lines = [l for i, l in enumerate(lines) if i not in drop]
        # the end of the page before, after its own last footnote marker: a page's notes may be printed under the
        # next page's text
        ptext, ppos = "", 0
        if prev_pg is not None:
            ptext = "\n".join(l for l, _ in body_lines[prev_pg[0]:prev_pg[1]])
            ppos = ptext.rfind(_MARK_END) + 1
        lines = _join_note_numbers(lines, expected, ptext[ppos:])
        fa, expected = _footnote_area(lines, expected)
        end = fa if fa is not None else len(lines)
        # the rest of a footnote begun on the page before: the lines after the last blank line above this page's notes
        if open_note is not None:
            b = end - 1
            while b > 0 and lines[b].strip():
                b -= 1
            if 0 < b < end - 1 and end - b <= 26 and not lines[b].strip():
                cont = [l.strip() for l in lines[b + 1:end] if l.strip()]
                footnotes[open_note] = footnotes[open_note] + " " + " ".join(cont)
                end = b
            else:
                # no blank line above it: the footnote's lines are longer than the body's (smaller type)
                k = _wide_tail(lines, end, note_w, body_w)
                if k is not None:
                    cont = [l.strip() for l in lines[k:end] if l.strip()]
                    footnotes[open_note] = footnotes[open_note] + " " + " ".join(cont)
                    end = k
        body = lines[:end]
        notes = _split_notes(lines, fa, expected, ptext[ppos:] + "\n" + "\n".join(body)) if fa is not None else []
        if notes:
            note_w += [len(l.strip()) for l in lines[fa:] if l.strip()]
            body_w += [len(l.strip()) for l in body if l.strip()]
        for n, nl in notes:
            footnotes[n] = " ".join(nl)
        open_note = None
        if notes:
            expected = notes[-1][0] + 1
            last = notes[-1][1][-1] if notes[-1][1] else ""
            if not OPEN_END_RE.search(last):
                open_note = notes[-1][0]
        elif fa is None and idx > 0 and footnotes and not OPEN_END_RE.search(footnotes[max(footnotes)]):
            open_note = None
        # take the markers of this page's footnotes out of the body, leaving a sentinel in their place (a page
        # without footnotes may carry the markers of notes printed under the next page's text)
        if notes:
            text = "\n".join(body)
            prev = None
            pos = 0
            if ptext and _find_marker(text, notes[0][0], 0) is None and _find_marker(ptext, notes[0][0], ppos):
                prev = ptext
                text = ptext + "\n" + text
                pos = ppos
            out = [text[:pos]]
            for n, _ in notes:
                f = _find_marker(text, n, pos)
                if not f:
                    continue
                b, e = f
                out.append(text[pos:b])
                out.append(f"{_MARK}{n}{_MARK_END}")
                pos = e
            out.append(text[pos:])
            body = "".join(out).split("\n")
            if prev is not None:
                k = prev.count("\n") + 1
                for j, l in enumerate(body[:k]):
                    body_lines[prev_pg[0] + j] = (l, body_lines[prev_pg[0] + j][1])
                body = body[k:]
        start = len(body_lines)
        for l in body:
            body_lines.append((l, pno))
        prev_pg = (start, len(body_lines))
    for n in list(footnotes):
        footnotes[n] = clean_text(footnotes[n])
    paras = _paragraphs(body_lines)
    return Doc(paras=paras, footnotes=footnotes, pages=npages, caption=caption, title=title)


_SIGN_DATE_RE = re.compile(r"^\s*(?:(?:Signed|Dated|Done|Ordered|Thus\s+done\s+and\s+signed)\s+(?:at\s+|in\s+)?)?"
                           r"New\s+Orleans,?\s+Louisiana,?\s+(?:on\s+)?this\b|^\s*(?:Signed|Dated|Done)\b.{0,60}\bday\s+of\b",
                           re.I)


def _title_in_sentence(l: str) -> bool:
    """A body line that names a judge's title ("When designated by a district court to do so, a United States
    Magistrate Judge may consider", "the Report and Recommendation of the United States Magistrate Judge, and the
    failure") rather than a signature's title line ("SUSIE MORGAN", "enior United States District Judge")."""
    m = SIGN_RE.search(l)
    rest = [w for w in (l[:m.start()] + " " + l[m.end():]).split() if any(ch.isalpha() for ch in w)]
    return len(rest) >= 3 and any(w[:1].islower() for w in rest)


def _signature_lines(lines: list) -> set:
    """Indices of signature-block lines: the judge's title, the rule above it, the name above that, and the line
    that dates the ruling ("New Orleans, Louisiana, this 30th day of January, 2024")."""
    out = set()
    for i, (l, _) in enumerate(lines):
        if ("Orleans" in l or "ORLEANS" in l or "day of" in l) and _SIGN_DATE_RE.search(l):
            out.add(i)
            if i + 1 < len(lines) and re.fullmatch(r"\s*\d{4}\.?\s*", lines[i + 1][0]):
                out.add(i + 1)
            continue
        if ("JUDGE" in l or "Judge" in l or "____" in l) and SIGN_RE.search(l) and not _title_in_sentence(l):
            out.add(i)
            for k in (i - 1, i - 2):
                if k >= 0:
                    s = lines[k][0].strip()
                    if s and (re.fullmatch(r"_{3,}|[-_ ]{3,}", s) or (s.upper() == s and len(s.split()) <= 6 and
                                                                     not END_SENT_RE.search(s) and len(s) < 50)):
                        out.add(k)
                    elif s:
                        break
            for k in (i + 1, i + 2):
                if k < len(lines) and _SIGN_TAIL_RE.match(lines[k][0]):
                    out.add(k)
                else:
                    break
            if _RULE_LINE_RE.match(l):
                # a signature with no title under it: "July 14, 2022" / "______" / "Judge Jay C. Zainey"
                if i > 0 and _DATE_LINE_RE.match(lines[i - 1][0]):
                    out.add(i - 1)
                for k in (i + 1, i + 2):
                    if k < len(lines) and _NAME_LINE_RE.match(lines[k][0]):
                        out.add(k)
                    else:
                        break
    return out


_RULE_LINE_RE = re.compile(r"^\s*_{4,}\s*$")
_DATE_LINE_RE = re.compile(r"^\s*(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}\.?\s*$")
# a judge's name under the rule ("Jay C. Zainey", "Judge Jay C. Zainey", "SUSIE MORGAN"): up to six capitalized words
_NAME_LINE_RE = re.compile(r"^\s*(?:(?:Chief\s+|Senior\s+)?Judge\s+|JUDGE\s+)?[A-Z][A-Za-z’'-]*\.?(?:\s+[A-Z][A-Za-z’'-]*\.?){1,5},?"
                           r"(?:\s+(?:Jr|Sr|III|II|IV)\.?)?\s*$")


_LAST_TOKEN_RE = re.compile(r"(?<!\S)(\S+?)\.[”’\"')\]]*\s*$")
_LINE_ABBR = {"v", "vs", "inc", "co", "corp", "ltd", "no", "nos", "cir", "dist", "ct", "civ", "proc", "fed", "app", "supp",
              "la", "ann", "art", "arts", "stat", "rev", "r", "p", "e.g", "i.e", "cf", "see", "n", "nn", "ass’n", "ass'n",
              "dep’t", "dep't", "sec", "ins", "nat’l", "nat'l", "int’l", "int'l", "univ", "hosp", "mgmt", "prods", "servs",
              "sys", "tech", "transp", "mfg", "bd", "cnty", "comm’n", "comm'n", "gov’t", "gov't", "auth", "admin", "dr",
              "mr", "mrs", "ms", "jr", "sr", "st", "ex", "rel", "al", "seq", "sub", "nom", "u.s", "s.ct", "l.l.c", "l.p",
              "p.c", "n.a", "s.a", "inst", "educ", "med", "prop", "elec", "envtl", "fin", "grp", "hous", "indus", "mut",
              "pharm", "ry", "sav", "sch", "soc", "tel", "util", "w.d", "e.d", "m.d", "s.d", "n.d", "d", "j", "jj",
              "u.s.c", "u.s.c.a", "c.f.r", "f.r.d", "b.r", "l.ed", "r.s", "c.c", "c.c.p", "rec", "doc", "docs", "ed", "eds"}


_DOTTED_ABBR_RE = re.compile(r"[a-z]{1,4}(?:\.[a-z]{1,4}){1,3}")


def _line_ends_sentence(line: str) -> bool:
    """Does the line end a sentence (a final period after an abbreviation such as "v." or "Inc." does not)?"""
    if not END_SENT_RE.search(line):
        return bool(_PAREN_END_RE.search(line))
    t = line.rstrip()
    if t.endswith(("”", "’", '"', ")", "]")) or not t.endswith("."):
        return True
    m = _LAST_TOKEN_RE.search(t)
    if not m:
        return True
    tok = m.group(1).lstrip("“\"‘'([").lower()
    if tok in ("id", "ibid"):
        return True
    if _DOTTED_ABBR_RE.fullmatch(tok):
        return False          # "(E.D.La." / "Nov. 4, 2022).": a court's abbreviation with periods inside
    return tok not in _LINE_ABBR and not (len(tok) == 1 and tok.isalpha())


_INDENT_RE = re.compile(r"^ {1,6}[A-Z“\"]")
_CITE_LINE_RE = re.compile(r"(?:See|Cf|Id|Accord|But|Compare)\b|[\w.,’'&\- ]{1,80}?\sv\.\s")
_CONNECTIVE_END = re.compile(r"(?i)\b(?:because|and|or|of|to|the|that|for|in|with|by|from|on|at|as|under|whether|which|against|"
                             r"between|regarding|concerning|upon|into|over|without|within|through|"
                             r"when|where|if|than|a|an|is|are|not|but|nor|its|their|his|her|was|were|has|have|does|did)\s*$")


def _paragraphs(lines: list) -> list:
    """Join body lines into headings and paragraphs."""
    sig = _signature_lines(lines)
    lens = sorted(len(l.strip()) for l, _ in lines if len(l.strip()) >= 30)
    width = lens[int(len(lens) * 0.75)] if lens else 80
    # the usual length of a line that runs on into a lower-case word
    cont = sorted(len(SENTINEL_RE.sub("", lines[i][0]).strip()) for i in range(len(lines) - 1)
                  if lines[i + 1][0].lstrip()[:1].islower() and len(lines[i][0].strip()) >= 30)
    full = cont[len(cont) // 2] if len(cont) >= 30 else 0
    indent = sum(1 for l, _ in lines if l.startswith(" ") and _INDENT_RE.match(l))
    use_indent = indent >= 3
    words = _Words(lambda: _counts(" ".join(l for l, _ in lines)))
    paras: list = []
    cur: list = []      # [(line, page)]
    styles: dict = {}   # heading style key -> level
    last_letter: dict = {}
    prev_head = False

    def flush():
        if cur:
            paras.append(_make_para(cur, words, width))
            cur.clear()

    n = len(lines)
    i = 0
    while i < n:
        line, page = lines[i]
        if i in sig:
            flush()
            prev_head = False
            i += 1
            continue
        s = line.strip()
        if not s:
            if cur and (_line_ends_sentence(cur[-1][0]) or cur[-1][0].rstrip().endswith(_MARK_END)):
                flush()
            i += 1
            continue
        prev = cur[-1][0] if cur else (None if not paras else ("" if paras[-1].kind == "h" else "."))
        nxt = None
        k = i + 1
        while k < n and k not in sig and not lines[k][0].strip():
            k += 1
        nxt = lines[k][0] if k < n else None
        ph = prev_head or (not cur and bool(paras) and paras[-1].kind == "h")
        h = _heading_of(s, prev, ph, nxt, width)
        if h and h[2] == "title" and use_indent and _INDENT_RE.match(line):
            h = None      # where paragraphs open indented, an indented line in title case opens a paragraph
        two = False
        if not h and nxt is not None and (LABEL_RE.match(s) or s.isupper()) and (
                not END_SENT_RE.search(s) or _ABBR_END_RE.search(s) or s.count("(") > s.count(")")):
            # a heading whose first line ends mid-phrase ("C. Breach of Contract and Breach of Implied Covenant of")
            ns = nxt.strip()
            if ns and len(ns) < 0.6 * width and not END_SENT_RE.search(ns[:-1] if ns.endswith(".") else ns):
                k2 = k + 1
                while k2 < n and k2 not in sig and not lines[k2][0].strip():
                    k2 += 1
                h = _heading_of(s + " " + ns, prev, ph, lines[k2][0] if k2 < n else None, 2 * width)
                if h:
                    two = True
                    i = k
        if h:
            label, text, style = h
            if not two and nxt is not None and text.count("(") > text.count(")"):
                # a heading whose record cite wraps ("A. Defendant Michael Stalbert’s motion for summary judgment
                # (Rec." / "Doc. 100)")
                ns = nxt.strip()
                if ns and len(ns) < 0.6 * width and ns.count(")") > ns.count("(") and k not in sig:
                    text = text + " " + ns
                    i = k
                    two = True
            # a heading that wraps: a long first line and a short second line that is not a sentence, or a heading
            # that stops on a connective ("Defendant is not entitled to judgment as a matter of law because")
            if not two and nxt is not None and _CONNECTIVE_END.search(text) and not END_SENT_RE.search(s):
                got, kk = [], k
                while kk < n and len(got) < 3:
                    ln = lines[kk][0].strip()
                    if not ln or kk in sig or len(ln) > 1.05 * width or NOT_HEAD_RE.search(ln):
                        got = []
                        break
                    got.append(ln)
                    kk += 1
                    if END_SENT_RE.search(ln) or len(ln) < 0.8 * width:
                        break         # the heading's last line ends a sentence or stops short of the margin
                k2 = kk
                while k2 < n and not lines[k2][0].strip():
                    k2 += 1
                after = lines[k2][0] if k2 < n else None
                if got and (not after or STARTS_NEW_RE.match(after.strip())):
                    text = text + " " + " ".join(got)
                    i = kk - 1
                    two = True
            if not two and nxt is not None and len(s) >= 0.55 * width and (not END_SENT_RE.search(s) or
                                                                          _ABBR_END_RE.search(s)):
                ns = nxt.strip()
                k2 = k + 1
                while k2 < n and not lines[k2][0].strip():
                    k2 += 1
                after = lines[k2][0] if k2 < n else None
                if (ns and len(ns) < 0.6 * width and (not after or STARTS_NEW_RE.match(after.strip())) and
                        ((style == "caps" and ns.upper() == ns) or
                         (style != "caps" and (ns[0].isupper() or (ns[0] == "§" and _ABBR_END_RE.search(s))))) and
                        not NOT_HEAD_RE.search(ns)):
                    text = text + " " + ns
                    k = k2 - 1
                    i = k
            flush()
            if label:
                kind = _label_kind(label, last_letter)
                core = label.strip("().")
                if kind.endswith(("A", "a")):
                    last_letter[kind] = core
                key = kind
            else:
                key = style.upper()
            if key not in styles:
                styles[key] = len(styles) + 1
            text = repair_words(clean_text(SENTINEL_RE.sub("", text)), words)
            paras.append(Para(kind="h", text=text, page=page, label=label, level=styles[key]))
            prev_head = True
            i += 1
            continue
        prev_head = False
        if cur:
            pl = cur[-1][0]
            starts_par = False
            if _line_ends_sentence(pl) or pl.rstrip().endswith(_MARK_END):
                plen = len(SENTINEL_RE.sub("", pl).strip())
                if plen < 0.84 * width:
                    starts_par = True
                elif use_indent and _INDENT_RE.match(line):
                    starts_par = True
                elif not use_indent and len(cur) >= 2 and STARTS_NEW_RE.match(s) and not _CITE_LINE_RE.match(s) and \
                        plen + 1 + len(s.split(" ", 1)[0]) < full:
                    # not the paragraph's first line (which is indented in print), and even with the next line's
                    # first word it would stop short of the usual length of a line that runs on (ragged right)
                    starts_par = True
            if starts_par:
                flush()
        cur.append((line, page))
        i += 1
    flush()
    return _merge_continuations(paras)


_LIST_START_RE = re.compile(r"^(?:\(?(?:\d{1,2}|[a-zA-Z]|[ivx]{1,4})\)|[ivx]{1,4}\.|[a-z]\.)\s")
_CONT_START_RE = re.compile(r"^(?:[a-z]|\.\s?\.|…|\[[a-z])")
_PAREN_CARRY_RE = re.compile(r"(?:(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s?\d{1,2},\s?)?"
                             r"(?:19|20)\d\d\)")


# a sentence that opens on the interests or principles the sentence before it states carries that paragraph on
_BACK_REF_RE = re.compile(r"In\s+light\s+of\s+(?:these|those)\s+(?:interests|principles|considerations|concerns|"
                          r"competing\s+interests|policies)\b")


def _continues(prev: str, cur: str) -> bool:
    """Does paragraph cur continue paragraph prev (a block quotation or list after a colon, a sentence carried over,
    or the citation that closes a block quotation)?"""
    p = prev.rstrip()
    if not p or not cur:
        return False
    if p.endswith(":"):
        return True
    # a quotation carried over: prev leaves a quotation open, and cur closes one before it opens any
    if p.count("“") > p.count("”"):
        c, o = cur.find("”", 0, 900), cur.find("“", 0, 900)
        if c >= 0 and (o < 0 or c < o):
            return True
    if _LIST_START_RE.match(cur) and (p.endswith((";", " or", " and", ":")) or not END_SENT_RE.search(p)):
        return True
    if _CONT_START_RE.match(cur) and not cur.startswith(("e.g.", "i.e.", "id.", "see ")):
        return True
    if _PAREN_CARRY_RE.match(cur) and p[-90:].count("(") > p[-90:].count(")"):
        return True           # "... (5th ed." / "2023); see also ...", "... at *2 (E.D.La." / "Nov. 4, 2022)."
    if _BACK_REF_RE.match(cur):
        return True           # "... when they perform their duties reasonably. Id." / "In light of these interests, ..."
    first = sentences(cur[:600])
    return bool(first) and cite_kind(first[0]) == "auth"


def _join_paras(a: Para, b: Para) -> Para:
    shift = len(a.text) + 1
    quotes = list(a.quotes) + [o + shift for o in b.quotes]
    if b.narrow and a.text.rstrip().endswith(":") and not b.text.startswith(("“", '"')) and _cited_close(b) and \
            not _IN_LIST_RX.search(a.text[-400:]):
        quotes.append(shift)      # an indented quotation, without quotation marks, after the court's colon
    last_page = a.breaks[-1][1] if a.breaks else a.page
    breaks = list(a.breaks)
    if b.page != last_page:
        breaks.append((shift, b.page))
    breaks += [(o + shift, pg) for o, pg in b.breaks]
    notes = list(a.notes) + [(o + shift, n) for o, n in b.notes]
    return Para(kind="p", text=a.text + " " + b.text, page=a.page, breaks=breaks, notes=notes, quotes=quotes)


# the colon that ends the paragraph closes an item of a list the paragraph already runs ("(B) that person claims an
# interest ... and is so situated that disposing of the action in the person's absence may:"), so the indented lines
# after it are the list's own sub-items, not a quotation that opens there
_IN_LIST_RX = re.compile(r":\s*[“\"]?\(?(?:[A-Za-z]|\d{1,2}|[ivx]{1,4})\)\s(?:(?!\.\s+[A-Z])[^:])*:\s*\Z")


def _cited_close(b: Para) -> bool:
    """Does the paragraph close on a citation: a footnote marker at its end, or a citation sentence?"""
    if b.notes and b.notes[-1][0] >= len(b.text) - 2:
        return True
    last = sentences(b.text)[-1:] if b.text else []
    return bool(last) and cite_kind(last[0]) == "auth"


def _merge_continuations(paras: list) -> list:
    out: list = []
    for p in paras:
        if out and p.kind == "p" and out[-1].kind == "p" and _continues(out[-1].text, p.text):
            out[-1] = _join_paras(out[-1], p)
        else:
            out.append(p)
    return out


_WORD_END_RE = re.compile(r"(?<![^\W\d_])[^\W\d_]++$")
_WORD_START_RE = re.compile(r"[^\W\d_]+")


def _drop_hyphen(left: str, right: str, words: _Words) -> bool:
    if not right or not right[0].islower() or not left[-1].isalpha():
        return False
    ma = _WORD_END_RE.search(left)
    mb = _WORD_START_RE.match(right)
    if not ma or not mb:
        return False
    a, b = ma.group(0), mb.group(0)
    fj = words.get(a + b)
    if fj < 20:
        return False
    return words.get(a) * 4 < fj or words.get(b) * 4 < fj


# a word that is never the second part of a hyphenated compound: after a spaced hyphen at a line's end, the hyphen
# is a dash ("controversy -" / "preferably in the removal petition", "by affidavit -" / "that support")
_DASH_NEXT_RE = re.compile(r"\A(?:that|which|who|whom|whose|but|if|when|where|while|although|because|unless|including|"
                           r"namely|not|[a-z]{3,20}(?:ably|ibly|ally|edly|ingly|ously|ively|ently|antly|arly))\b")


# a line that ends a sentence or a clause, so the next line does not wrap from it
_CLAUSE_END_RX = re.compile(r"[.;:?!)\]”’\"]\s*$")


def _narrow(lines: list, width: float) -> bool:
    """Do the paragraph's lines wrap well short of the margin, as an indented block quotation's do ("(a) the expert’s
    scientific, technical, or other specialized" / "knowledge will help the trier of fact to understand the")? At least
    three lines, none longer than NARROW_MAX of the usual line, and at least one that wraps into a lower-case word. A
    list the court writes itself, one short item a line, does not wrap."""
    if width < 60 or len(lines) < 3:
        return False
    texts = [SENTINEL_RE.sub("", l).strip() for l, _ in lines]
    if max(len(t) for t in texts) > NARROW_MAX * width:
        return False
    wraps = sum(1 for a, b in zip(texts, texts[1:]) if a and b and b[0].islower() and not _CLAUSE_END_RX.search(a))
    return wraps >= 1


NARROW_MAX = 0.75


def _make_para(lines: list, words: _Words, width: float = 0) -> Para:
    first_page = lines[0][1]
    text = ""
    page = first_page
    for line, pg in lines:
        s = line.strip()
        if pg != page:
            s = f"{_PAGE}{pg}{_PAGE_END}" + s
            page = pg
        if not text:
            text = s
            continue
        if text.endswith(" -"):
            # "Wal -" / "Mart Stores": a hyphen the extraction spaced; "in controversy -" / "preferably in the
            # removal petition": a dash, since no compound ends in that word
            text = text[:-2] + ("—" if _DASH_NEXT_RE.match(SENTINEL_RE.sub("", s).lstrip()) else "-") + s.lstrip()
        elif text.endswith("-") and not text.endswith("--"):
            nxt = SENTINEL_RE.sub("", s)
            if _drop_hyphen(text[:-1], nxt, words):
                text = text[:-1] + s
            else:
                text = text + s
        elif text.endswith(("—", "–")):
            text = text + s
        else:
            text = text + " " + s
    text = _wordperfect(text, words)
    text = clean_text(text)
    # take the sentinels out, keeping their offsets
    breaks, notes = [], []
    out = []
    pos = 0
    clean_len = 0
    for m in SENTINEL_RE.finditer(text):
        seg = text[pos:m.start()]
        out.append(seg)
        clean_len += len(seg)
        if m.group(0)[0] == _MARK:
            notes.append((clean_len, int(m.group(1))))
        else:
            breaks.append((clean_len, int(m.group(1))))
        pos = m.end()
    out.append(text[pos:])
    text = "".join(out)
    if notes or breaks:
        # a sentinel removed between two spaces leaves a double space
        fixed = []
        shift = 0
        res = []
        i = 0
        drop_at = [k for k in range(1, len(text)) if text[k] == " " and text[k - 1] == " "]
        if drop_at:
            ds = set(drop_at)
            res = [ch for k, ch in enumerate(text) if k not in ds]

            def adj(off):
                return off - sum(1 for d in drop_at if d < off)
            text = "".join(res)
            notes = [(adj(o), n) for o, n in notes]
            breaks = [(adj(o), p) for o, p in breaks]
        del fixed, shift, i
    text2 = text.strip()
    lead = len(text) - len(text.lstrip())
    if lead:
        notes = [(max(0, o - lead), n) for o, n in notes]
        breaks = [(max(0, o - lead), p) for o, p in breaks]
    breaks = [(o, p) for o, p in breaks if 0 < o < len(text2)] if breaks else []
    page0 = first_page
    if breaks and breaks[0][0] == 0:
        page0 = breaks[0][1]
    return Para(kind="p", text=text2, page=page0, breaks=breaks, notes=notes, narrow=_narrow(lines, width))


# ------------------------------------------------------------------------------------------------ units

# Abbreviations after which a period does not end a sentence when a capitalized word follows (a case name continues):
# "Lincoln Prop. Co.", "Bell Atl. Corp. v.", "Miss. Bureau", "St. Paul".
ABBR = {
    "prop", "props", "ins", "sec", "secs", "inst", "educ", "med", "corp", "co", "inc", "ltd", "bros", "mfg", "servs", "serv",
    "univ", "dist", "cnty", "par", "hosp", "mgmt", "assocs", "indus", "grp", "prods", "techs", "tech", "sys", "elecs",
    "elec", "hous", "transp", "fin", "fed", "nat", "natl", "int", "intl", "am", "atl", "pac", "gen", "chem", "envtl", "mut",
    "cas", "sur", "mktg", "invs", "inv", "hldgs", "enters", "res", "def", "pub", "dev", "auth", "admin", "agric", "ctr",
    "exch", "fid", "guar", "indem", "ret", "sav", "sch", "tel", "tr", "util", "cmty", "constr", "contr", "distrib",
    "equip", "lab", "nw", "ne", "sw", "se", "pet", "prod", "ry", "ref", "bd", "comm", "commc", "dep", "dept", "gov", "govt",
    "ass", "assn", "fla", "tex", "la", "miss", "ala", "cal", "ga", "ill", "mich", "pa", "va", "wash", "mass", "ky", "tenn",
    "ark", "okla", "colo", "ariz", "md", "minn", "mo", "neb", "nev", "conn", "del", "ind", "iowa", "kan", "me", "mont",
    "or", "ore", "wis", "wyo", "vt", "nh", "nj", "nm", "ny", "nc", "nd", "sc", "sd", "wva", "ct", "app", "sup", "super",
    "mr", "mrs", "ms", "dr", "st", "jr", "sr", "ste", "mt", "ft", "jan", "feb", "mar", "apr", "aug", "sept", "sep", "oct",
    "nov", "dec", "no", "nos", "doc", "docs", "rec", "cir", "supp", "civ", "crim", "evid", "proc", "stat", "ann", "rev",
    "art", "arts", "pt", "ch", "cl", "op", "vol", "ed", "eds", "pp", "para", "paras", "subd", "amend", "reg", "regs",
    "cong", "sess", "rep", "h.r", "s", "u.s", "v", "vs", "al", "seq", "etc", "ex", "rel", "cf", "e.g", "i.e", "viz",
    "approx", "dkt", "ecf", "fig", "hon", "prof", "gov", "sen", "rep", "lt", "sgt", "capt", "col", "gen", "adm",
    "coll", "acad", "ass’n", "dep’t", "nat’l", "int’l", "gov’t", "comm’n", "fed’n", "prof’l", "reg’l", "emp’rs",
    "ass'n", "dep't", "nat'l", "int'l", "gov't", "comm'n", "fed'n", "prof'l", "reg'l", "emp'rs", "mech", "metro", "mun",
    "comp", "cos", "dists", "elecs", "eng", "eng’g", "eng'g", "fam", "hosps", "info", "lab", "mfrs", "mgmt", "nav",
    "ord", "org", "orgs", "phar", "pharm", "pharms", "rehab", "rels", "sch", "schs", "soc", "spec", "sub", "telecomms",
    "twp", "w", "e", "n", "so", "ent", "ents", "petroleum", "dredging", "intel", "coord", "opp", "opp’n", "mem",
    "mot", "resp", "suppl", "decl", "aff", "dep", "tr", "trs", "exs", "atty", "attys", "hr", "ins", "invest", "wkly",
    "bankr",
    # more of the Bluebook's abbreviations in case names ("Delta & Pine Land Co. v. Nationwide Agribus. Ins. Co.")
    "agribus", "advert", "assoc", "ave", "bhd", "bldg", "bus", "comm’r", "comm'r", "commc’n", "commc'n", "condo", "consol",
    "cont’l", "cont'l", "coop", "corr", "det", "dir", "div", "econ", "env’t", "env't", "exam’r", "exam'r", "exec", "indep",
    "liab", "litig", "maint", "mfr", "mkt", "mem’l", "mem'l", "merch", "mortg", "p’ship", "p'ship", "pers", "prot",
    "publ’n", "publ'n", "publ’g", "publ'g", "rd", "reprod", "s’holder", "s'holder", "sec’y", "sec'y", "subcomm",
    "telecomm", "tpk", "transcon", "unif", "vill", "pros", "profs", "props", "ass’ns", "ass'ns", "cos", "cmtys",
}
# Words that commonly open a sentence after an abbreviation that ends one ("filed by ABC, Inc. The Court ...").
STARTERS = {
    "the", "this", "that", "these", "those", "a", "an", "in", "it", "its", "if", "when", "where", "while", "because",
    "although", "though", "however", "thus", "therefore", "accordingly", "moreover", "further", "furthermore", "finally",
    "here", "see", "id", "cf", "but", "and", "or", "nor", "plaintiff", "plaintiffs", "defendant", "defendants", "under",
    "on", "for", "as", "to", "at", "after", "before", "by", "courts", "such", "each", "any", "even", "only", "we", "i",
    "he", "she", "they", "there", "since", "unless", "upon", "with", "without", "rule", "section", "similarly",
    "likewise", "nevertheless", "nonetheless", "instead", "rather", "indeed", "also", "additionally", "second", "third",
    "first", "next", "then", "once", "not", "nothing", "all", "both", "neither", "either", "most", "many", "some",
    "other", "another", "what", "whether", "who", "how", "why", "absent", "applying", "considering", "given",
    "generally", "ordinarily", "typically", "importantly", "specifically", "thereafter", "subsequently", "according",
    "following", "because", "summary", "no", "none", "one", "two", "federal", "although", "consequently", "hence",
    "notably", "ultimately", "still", "yet", "otherwise", "conversely", "alternatively", "regardless", "relatedly",
}

_BOUNDARY_RE = re.compile(r"[.?!][”’\"')\]]*(?= (?=[A-Z“\"‘'\[§0-9]))")
_TOKEN_BEFORE_RE = re.compile(r"(\S+)$")
# a pin cite's period before a sentence the ruling opens in lower case ("Id. at 315. when the transferee venue ...")
_PIN_LOWER_RE = re.compile(r" at \*?\d{1,5}(?:[-–]\d{1,5})?\.(?= (?:when|where|if|while|because|although|the|a|an|in|"
                           r"under|courts?|this|that|these|it|however|thus|accordingly)\b)")
_NEXT_WORD_RE = re.compile(r"^ [“\"‘'\[(]*([A-Za-z][A-Za-z’']*)")
_CASE_SOON_RE = re.compile(r"^.{0,70}?(?:\sv\.\s|,\s\d{1,4}\s(?:U\.\s?S\.|F\.|S\.\s?Ct\.|So\.|F\.\s?Supp\.|F\.\s?App)|,\s(?:19|20)\d\d\sWL\s)")


def _is_boundary(text: str, end: int) -> bool:
    """Does the sentence-final punctuation run text[:end] end a sentence (a single space and a capital follow)?"""
    j = end
    while j > 0 and text[j - 1] in "”’\"')]":
        j -= 1
    punct = text[j - 1]
    closers = end - j
    if punct in "?!":
        return True
    seg = text[max(0, j - 40): j - 1] if j - 1 > 0 else ""
    tok = seg[seg.rfind(" ") + 1:] if seg and not seg[-1].isspace() else ""
    if tok and ("\n" in tok or "\t" in tok):
        tok = tok.split()[-1]
    nxt = text[end + 1: end + 2]
    nw = _NEXT_WORD_RE.match(text[end: end + 40])
    nword = nw.group(1) if nw else ""
    if closers:
        # ".)" or ".”": a sentence ends unless an abbreviation sits inside the closer ("(Africk, J.)" is followed by ".")
        return True
    core = tok.lstrip("“\"‘'([")
    if not core:
        return True
    low = core.lower()
    if core in ("Id", "id", "Ibid", "ibid"):
        return True
    if core[-1].isdigit() or core[-1] in ")]%*":
        return True
    if len(core) == 1 and core.isupper():
        return False          # an initial: "Lance M. Africk", "Fed. R. Civ. P. 56"
    if core in ("v", "vs"):
        return False          # a sentence never ends at "v.": "Collins v. A.B.C. Marine Towing", "Wright v. AT & T Mobility"
    if "&" in core and core.isupper() and nword[:1].isupper():
        return True           # "No party objected to the R&R. The Court thus reviews the R&R for clear error."
    if len(core) > 2 and core[-2] == "/" and core[-1].isupper():
        return False          # "In re Cooper/T. Smith"
    if nxt.isdigit():
        return low.rstrip(".") not in ABBR and "." not in core and len(core) > 3 and core.islower()
    if nword == "A" and low in ("civ", "civil", "cv"):
        return False          # "Davis v. State Farm, Civ. A. Nos. 06-560, ..."
    if core == "CODE" and nword.isupper():
        return False          # "LA. CODE. CIV. PROC. art. 893" (a stray period in small capitals)
    if "." in core or low in ABBR or low.rstrip("’'s") in ABBR:
        if nword == "Rule" and low.replace(".", "") in ("frcp", "fedrcivp", "fre", "fedrevid"):
            return False      # "pursuant to F.R.C.P. Rule 12(b)(6)"
        if (nword.lower() in STARTERS) and not _CASE_SOON_RE.match(text[end:end + 90]):
            return True
        return False
    if core[0].isupper() and len(core) <= 5 and not _VOWEL_RX.search(low):
        return False          # "Sch. Dist.", "Mgmt. Co."
    if core[0].isupper() and len(core) <= 6 and _CASE_SOON_RE.match(text[end:end + 90]) and nword[:1].isupper() and \
            nword.lower() not in STARTERS:
        return False          # "Houston Indep. Sch. Dist., 113 F.3d"
    return True


_VOWEL_RX = re.compile(r"[aeiouy]")
QUOTE_REACH = 600


def _inside_quote(text: str, pos: int, e: int) -> bool:
    """Is text[e] inside a double quotation that opened in text[pos:e] and closes within QUOTE_REACH characters? A
    quotation of several sentences stays one unit, so a draft never opens a quotation it does not close."""
    seg = text[pos:e]
    if seg.count("“") > seg.count("”"):
        k = text.find("”", e, e + QUOTE_REACH)
        # a quotation the PDF never closes ("“Therefore, even when ... differences. Similarly situated ... the
        # employees “have different supervisors ...”"): the next mark opens another quotation
        return k >= 0 and text.find("“", e, k) < 0
    if seg.count('"') % 2:
        return text.find('"', e, e + QUOTE_REACH) >= 0
    return False


_MEMO_MAX = 20000
_SENT_MEMO: dict = {}
_KIND_MEMO: dict = {}


def sentences(text: str) -> list:
    """The text cut at sentence ends (legal citations and abbreviations kept whole)."""
    got = _SENT_MEMO.get(text)
    if got is not None:
        return list(got)
    out = _sentences(text)
    if len(_SENT_MEMO) >= _MEMO_MAX:
        _SENT_MEMO.clear()
    _SENT_MEMO[text] = tuple(out)
    return out


def _sentences(text: str) -> list:
    out = []
    pos = 0
    ends = [m.end() for m in _BOUNDARY_RE.finditer(text)]
    lower = {m.end() for m in _PIN_LOWER_RE.finditer(text)} if " at " in text else ()
    if lower:
        ends = sorted(set(ends) | lower)
    for e in ends:
        if (e in lower or _is_boundary(text, e)) and not _inside_quote(text, pos, e):
            out.append(text[pos:e])
            pos = e + 1
    if pos < len(text):
        out.append(text[pos:])
    return [s for s in out if s]


# --- citation sentences

REPORTER = (r"(?:U\.\s?S\.?|S\.\s?Ct\.|L\.\s?Ed\.\s?2d|L\.\s?Ed\.|F\.\s?4th|F\.\s?3d|F\.\s?2d|F\.\s?Supp\.\s?3d|F\.\s?Supp\.\s?2d|"
            r"F\.\s?Supp\.|F\.\s?App['’]?x|Fed\.\s?App['’]?x|Fed\.\s?Appx\.?|Fed\.\s?App\.|F\.\s?App\.|F\.R\.D\.|B\.R\.|So\.\s?3d|So\.\s?2d|So\.|F\.|"
            r"Fed\.\s?Cl\.|Bankr\.|Ct\.\s?Cl\.|T\.C\.|A\.\s?[23]d|P\.\s?[23]d|N\.E\.\s?[23]d|N\.W\.\s?[23]d|S\.E\.\s?[23]d|"
            r"S\.W\.\s?[23]d|Cal\.\s?Rptr\.)")
CITE_RX = re.compile(r"(?<![\w.§])\d{1,4}\s+" + REPORTER + r"\.?\s+(?:\(\d{1,2}\s[A-Z][A-Za-z.]{1,9}\)\s+)?"
                     r"(?:\d{1,5}|(?:at\s+){1,2}\*?\d{1,5})(?![\d])")      # "7 U.S. (3 Cranch) 267"
WL_RX = re.compile(r"(?<![\w])(?:19|20)\d\d\s+(?:WL|U\.\s?S\.\s?(?:Dist\.|App\.)\s?LEXIS|LEXIS)\s+\d{3,9}(?![\d])")
SIGNAL_RX = re.compile(r"^(?:See,?\s+e\.g\.,?|See\s+also,?\s+e\.g\.,?|See\s+also,?|See\s+generally|See,|See|Cf\.,?|But\s+see|"
                       r"But\s+cf\.|Accord,?|Compare|E\.g\.,|Contra|And\s+see|see,?\s+e\.g\.,?|see\s+also,?\s+e\.g\.,?|see\s+also,?|"
                       r"see\s+generally|see,|see|cf\.,?|accord,?|but\s+see|e\.g\.,)\s+")
# "Id.", "Id. at 678", "Id. at *3 n.4", "Id. at pp. 5-7", "Id. at note 15", "Id. at (c)(5)", "Id. ¶ 2", "Id. at § 78u-4(b)"
ID_RX = re.compile(r"^(?:Id|id|Ibid|ibid)\.?(?:,?\s+(?:at\s+(?:pp?\.\s*|notes?\s+|n\.\s*)?(?:\*?\d|\()[\d\-–,\s*n.:¶§&()a-zA-Z]*|"
                   r"(?:at\s+)?[¶§]+\s*[\w\-–,.()\s]*))?$")
RULE_CITE_RX = re.compile(
    r"^(?:Fed(?:eral|\.)\s?R(?:ules?|\.)?\s?(?:of\s+)?(?:Civ(?:il|\.)|Evid(?:ence|\.)|App(?:ellate|\.)|Crim(?:inal|\.)|Bankr\.)\s?"
    r"(?:P(?:roc(?:edure|\.)?|ro\.|\.)?\s?)?\d[\w().\-–, ’'&“”\":§]*|"
    r"FED\.\s?R\.\s?(?:CIV|EVID|APP|CRIM|BANKR)\.\s?(?:P(?:ROC?)?\.?)?\s?\d[\w().\-–, ’'&“”\":§]*|"
    r"(?:Local|L\.)\s?(?:Civil\s+)?R(?:ule|\.)?\s?\d[\w().\-–, ]*|LR\s?\d[\w().\-–, ]*|"
    r"\d+\s+U\.\s?S\.\s?C\.?(?:\s?A\.)?\s?§*\s?[\w().\-–, &]*(?:et seq\.)?|§+\s?\d[\w().\-–, :&]*|\d+\s+C\.F\.R\.\s?§*\s?[\w().\-–, ]*|"
    r"(?i:La\.\s?(?:Civ(?:il|\.)\s?)?(?:Code|C\.C\.P?\.|R\.\s?S\.|Rev\.\s?Stat\.(?:\s?Ann\.)?|Stat\.\s?Ann\.|Code\s?Civ\.\s?Proc\.|"
    r"Code\s?Evid\.)\s?(?:Ann\.\s?)?(?:art(?:s|icles?)?\.?|§+)?\s?[\w:().\-–, &]*)|"
    r"La\.\s?C\.C\.\s?(?:art\.?\s?)?[\w().\-–, ]*|LSA-R\.S\.\s?[\w:().\-–, ]*|"
    r"U\.\s?S\.\s?Const\.[\w\s.,§]*|La\.\s?Const\.[\w\s.,§]*|Restatement[\w\s().,§'’]*|"
    r"Gen(?:eral|\.)\s?Order\s?(?:No\.\s?)?\d{2,4}-\d{1,4}[\w\s().,\-–]*|"
    r"\d+[A-Z]?\s+(?i:(?:Charles\s+(?:Alan|A\.)\s+)?Wright)[\w\s.,&'’§()\-–:]*|\d+\s+(?:James\s+Wm\.\s+)?(?i:Moore['’]s\s+Federal\s+Practice)[\w\s.,&§()\-–'’]*|"
    r"Black['’]s\s+Law\s+Dictionary[\w\s().,]*|S\.\s?Rep\.[\w\s.,()\-–]*|H\.R\.\s?Rep\.[\w\s.,()\-–]*|"
    r"\d+\s+Fed\.\s?Reg\.[\w\s.,()\-–]*|Pub\.\s?L\.[\w\s.,()\-–]*)$")
RECORD_RX = re.compile(r"(?:\bR\.\s?Docs?\.?-?|\bRec\.\s?(?:Docs?\.?-?)?|\bECF\s+Nos?\.?|\bDoc(?:ument)?\.?\s+Nos?\.?|\bDkt\.?\s+(?:Nos?\.\s+)?|"
                       r"\bRecord\s+Doc(?:ument)?\.?)\s*\d|\bDoc\.\s?\d{1,4}(?:-\d{1,3})?,?\s+at\s+(?:pp?\.\s?)?\d")
RECORD_SENT_RX = re.compile(r"^(?:(?:See|see|Cf\.|cf\.|See also)\s+)?(?:R\.\s?Docs?\.?-?|Rec\.\s?(?:Docs?\.?-?)?|ECF\s+Nos?\.?|Doc(?:ument)?\.?\s+Nos?\.?|"
                            r"Dkt\.?|Record\s+Doc(?:ument)?\.?)\s*\d[^\n]{0,300}$")
_NAME_OK_RX = re.compile(r"^(?:In\s+re|Ex\s+parte|Matter\s+of|In\s+the\s+Matter\s+of|Estate\s+of|United\s+States\s+(?:ex\s+rel\.|v\.))|"
                         r"\s(?:v\.?|V\.)\s(?=[A-Z0-9“\"]|[a-z]{1,3}[A-Z])")
_V_SPLIT_RX = re.compile(r"\s(?:v\.?|V\.)\s")
_PROSE_IN_NAME = re.compile(r"\b(?:held|holding|explained|noted|stated|found|concluded|recognized|observed|reasoned|court|is|are|was|"
                            r"were|must|may|should|shall|will|would|can|could|has|have|had|that|which|because|when|where|"
                            r"under|whether)\b")
# lower-case words a party's name can hold before "v." ("Doe ex rel. Doe", "Jones, individually and on behalf of all others
# similarly situated", "Bd. of Comm'rs of the Port of New Orleans")
_NAME_LOWER = {"of", "the", "and", "for", "ex", "rel.", "rel", "et", "al.", "al", "d/b/a", "f/k/a", "a/k/a", "n/k/a", "o/b/o",
               "on", "behalf", "in", "re", "de", "la", "le", "du", "des", "del", "da", "van", "von", "der", "y", "to", "a",
               "an", "at", "by", "with", "from", "its", "his", "her", "their", "as", "individually", "similarly",
               "situated", "others", "all", "official", "capacity", "next", "friend", "through", "ux.", "ux", "vir",
               "minor", "child", "children", "deceased", "estate", "trustee", "trust", "parte", "matter", "or"}


def _prose_before_v(name: str) -> bool:
    """Is the text before "v." prose rather than a party's name ("Plaintiff does not provide any legal authority except
    for Amador v. Vasquez")? Three or more lower-case words of three letters or more that a name does not hold (a
    letter-spaced name, "Unit ed St at e s v. P atters o n", is still a name)."""
    n = 0
    for w in name.split():
        w = w.strip(",;:()“”\"'’")
        if len(w) > 2 and w[:1].islower() and w.lower() not in _NAME_LOWER:
            n += 1
            if n >= 3:
                return True
    return False


# the name of a rule or statute at the head of a citation clause; the words after it must be a citation's words
_RULE_NAME_RX = re.compile(
    r"(?:Fed(?:eral|\.)\s?R(?:ules?|\.)?\s?(?:of\s+)?(?:Civ(?:il|\.)|Evid(?:ence|\.)|App(?:ellate|\.)|Crim(?:inal|\.)|Bankr\.)\s?"
    r"(?:P(?:roc(?:edure|\.)?|ro\.|\.)?\s?)?|FED\.\s?R\.\s?(?:CIV|EVID|APP|CRIM|BANKR)\.\s?(?:P(?:ROC?)?\.?)?\s?|"
    r"(?:Local|L\.)\s?(?:Civil\s+)?R(?:ule|\.)?\s?|"
    r"LR\s?|\d+\s+U\.\s?S\.\s?C\.?(?:\s?A\.)?\s?|\d+\s+C\.F\.R\.\s?|(?i:La\.\s?(?:Civ(?:il|\.)\s?)?(?:Code|C\.C\.P?\.|R\.\s?S\.|"
    r"Rev\.\s?Stat\.(?:\s?Ann\.)?|Stat\.\s?Ann\.|Code\s?Civ\.\s?Proc\.|Code\s?Evid\.)\s?(?:Ann\.\s?)?)|La\.\s?C\.C\.\s?|LSA-R\.S\.\s?|(?=§))")
_RULE_WORD_RX = re.compile(r"[A-Za-z][A-Za-z’']{2,}")
_RULE_TAIL_WORDS = {
    "and", "et", "seq", "cmt", "note", "notes", "advisory", "committee", "committee’s", "committee's", "amendment",
    "amendments", "art", "arts", "article", "articles", "rule", "rules", "para", "subd", "supp", "ann", "west", "app",
    "see", "also", "the", "part", "united", "states", "district", "court", "eastern", "louisiana", "for", "local",
    "civil", "procedure", "evidence", "federal", "title", "chapter", "section", "sections", "subsection", "code",
    "revised", "statutes", "statute", "annotated", "stat", "rev", "civ", "proc", "evid", "crim", "fed", "prior",
    "current", "version", "former", "repealed", "amended", "supplement", "comm", "explanatory", "revised", "pro",
    "bankr", "code", "rev"}


def _rule_prose(c: str) -> bool:
    """Is the clause a sentence that opens with a rule's name ("Federal Rule of Civil Procedure 16(b) governs the
    amendment of pleadings ...") rather than a citation to it ("Fed. R. Civ. P. 16(b)(4) advisory committee's note")?"""
    m = _RULE_NAME_RX.match(c)
    if not m:
        return False
    return any(w.lower() not in _RULE_TAIL_WORDS for w in _RULE_WORD_RX.findall(c, m.end()))


def _strip_parens(s: str) -> str:
    """s without its trailing parenthetical groups and subsequent history ("(5th Cir. 2019) (quoting ...)")."""
    s = s.rstrip()
    for _ in range(12):
        if s.endswith(").") or s.endswith(").”"):
            s = s[:s.rindex(")") + 1]          # "(E.D. La. Oct. 12, 2023). (quoting ...)"
        if not s.endswith(")"):
            break
        depth = 0
        k = len(s) - 1
        while k >= 0:
            ch = s[k]
            if ch == ")":
                depth += 1
            elif ch == "(":
                depth -= 1
                if depth == 0:
                    break
            k -= 1
        if k < 0:
            break
        s = s[:k].rstrip()
    return s


def _split_clauses(s: str) -> list:
    """s cut at semicolons outside parentheses."""
    if ";" not in s:
        s = s.strip()
        return [s] if s else []
    out, depth, start = [], 0, 0
    for k, ch in enumerate(s):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            out.append(s[start:k])
            start = k + 1
    out.append(s[start:])
    return [c.strip() for c in out if c.strip()]


_DIGIT_RX = re.compile(r"\d")
_HISTORY_RX = re.compile(r",\s*(?:cert\.|aff['’]d|rev['’]d|vacated|abrogated|overruled|modified|opinion|reh['’]g|(?:as\s+)?amended|on\s+reh|"
                         r"R\.\s?&\s?R\.|(?:report\s+and\s+recommendation|recommendation)\s+adopted|adopted\b|"
                         r"appeal\s+dismissed|dismissed\b|superseded|withdrawn|writ\s+(?:denied|granted|not\s+considered))")
# Words after "as amended" that make the clause a sentence about its source, not subsequent history: "28 U.S.C.
# § 1441(a), as amended, currently states: “Except as otherwise ...”" (Judge Morgan's Dufrene v. Pinnacle Energy had
# been read as a citation and joined to the sentence before it).
_SOURCE_SAYS_RX = re.compile(r"\b(?:states|provides|reads|permits|requires|allows|authorizes|governs|prohibits|mandates|directs)\b"
                             r"(?:\s*[:,“\"]|\s+(?:that|in\s+(?:relevant|pertinent)\s+part)\b)|\bas\s+follows\b")
# "McGill v. BP, 830 Fed. App’x. 430, 433 (2020), citing Curtis v. M&S Petroleum, Inc., 174 F.3d 661": read only when the
# words on both sides are citations ("In Smith, 1 F.3d at 5, quoting Doe, the court held ..." is a sentence)
_CITING_RX = re.compile(r",\s*(?:citing|quoting)\s+")
# what may follow a citation's first page: pins, a footnote ("at 590 n.5", "at 327 n.1", "338 n. 7"), a star page
# written apart ("2020 WL 759567 * 22")
_PIN_TAIL_RX = re.compile(r"\A(?:,?\s*(?:at\s+)?\*?\s?[\-–]?\d[\d\-–,\s*]*)?(?:,?\s*(?:n|nn)\.\s*\d+(?:[-–]\d+)?)?"
                          r"(?:\s*&\s*n\.\s*\d+)?(?:,\s*Nos?\.\s*(?:Civ\.?\s*A\.?\s*)?[\w\-–:/]{1,20})?\s*$")
# a docket number before the reporter ("Civ. A. No. 99-0628,", "No. 3:14–CV–367,", "Civ. A. Nos. 15-129 c/w 15-154,",
# "No. CV 14-1900,", "CV. 09-00135 DAE-KSC,"): its words and numbers never hold a period, and the separators never hold
# a letter, so the parts cannot be read two ways
_DOCKET_RX = re.compile(r",\s*(?:Civ(?:il)?\.?\s*)?(?:A(?:ction)?\.?\s*)?(?:Case\s+)?(?:Nos?\.|CV\.?)\s*"
                        r"(?:(?:CV|CIV\.?\s?A\.?|Civ\.?\s?A\.?|C\.A\.)\s*)?[\w:/]+"
                        r"(?:(?:\s?[\-–]\s?|\s*,\s*Nos?\.\s*|\s*[,&]\s*|\s+c/w\s+|\s+)[\w:/]+){0,14}\s*,\s*$|,\s*Nos?\.\s*$")
# a parallel citation after the first ("511 U.S. 375, 377, 114 S. Ct. 1673, 128 L. Ed. 2d 391"; "477 U.S. at 248, 106 S.Ct.
# at 2510"; "571 U.S. at 157, n.10, 134 S.Ct. 746"; "262 F. App’x 636, 2008 WL 217764")
_PARALLEL_RX = re.compile(r"(?:[-–]\d{1,5})?(?:,\s*(?:at\s+)?\*?\d{1,5}(?:[-–]\d{1,5})?(?:\s?(?:n|nn)\.\s*\d+)?){0,3}"
                          r"(?:,?\s?(?:n|nn)\.\s*\d+)?,\s*(?:\d{1,4}\s+" + REPORTER + r"\.?\s+(?:at\s+)?\*?\d{1,5}|"
                          r"(?:19|20)\d\d\s+(?:WL|U\.\s?S\.\s?(?:Dist\.|App\.)\s?LEXIS|LEXIS)\s+\d{3,9})(?![\d])")
# a case name that ends in an entity's abbreviation and lacks the comma before the reporter ("Batson v. Neal Spelce
# Assocs., Inc. 765 F.2d 511")
_ENTITY_END_RX = re.compile(r"(?:\bInc|\bCo|\bCorp|\bLtd|\bL\.L\.C|\bLLC|\bL\.P|\bAss['’]n|\bAssocs|\bIndus)\.?$")
# a treatise ("10A CHARLES ALAN WRIGHT, ARTHUR R. MILLER & MARY KAY KANE, FEDERAL PRACTICE AND PROCEDURE § 2727.1";
# "4 NEWBERG AND RUBENSTEIN ON CLASS ACTIONS § 13:24", after a section title): its words are capitalized
_TREATISE_RX = re.compile(r"\A(?:([A-Z][^,;§()]{0,120}),\s+)?\d{1,3}[A-Z]?\s+([A-Z][^;§]{2,200}?)\s?§{1,2}\s?\d[\w:.\-–]*"
                          r"(?:,\s*at\s+\d[\d\-–]*)?")
_AUTHOR_WORDS = {"&", "and", "et", "al.", "al", "de", "van", "von"}
_COMPARE_WITH_RX = re.compile(r",\s+with\s+(?=[A-Z])")


def _treatise(c: str) -> bool:
    """A treatise cite: "10A Charles Alan Wright et al., Federal Practice and Procedure § 2727 (4th ed.)", the author's
    words capitalized and the title holding a word in lower case (so "28 U.S.C. § 1332" after a clause of prose is not
    one)."""
    m = _TREATISE_RX.fullmatch(c)
    if not m:
        return False
    author, title = m.group(1) or "", m.group(2)
    if not re.search(r"[a-z]", title):
        return False
    if any(not (w[:1].isupper() or w.lower() in _AUTHOR_WORDS) for w in author.replace(",", " ").split()):
        return False
    words = title.replace("&", " ").replace(",", " ").split()
    return all(w[:1].isupper() or w.lower() in SMALL_WORDS or w[:1].isdigit() for w in words)


def _cite_clause(c: str) -> str:
    """'auth' | 'record' | '' for one clause of a citation sentence."""
    c = c.strip().rstrip(".").strip()
    compare = c.startswith(("Compare ", "compare "))
    c = SIGNAL_RX.sub("", c, count=1).strip()
    if not c:
        return ""
    if compare and _COMPARE_WITH_RX.search(c):
        # "Compare A, 1 F.3d 1 (5th Cir. 2001), with B, 2 F.3d 2 (5th Cir. 2002)"
        parts = [_cite_clause(p) for p in _COMPARE_WITH_RX.split(c)]
        return "" if "" in parts else ("auth" if "auth" in parts else "record")
    if not _DIGIT_RX.search(c):
        # without a number, only "Id." and a rule-like source ("U.S. Const. art. III", "Restatement") cite
        if c[:1] in "Ii" and ID_RX.match(c):
            return "auth"     # "Id. at (a)"
        c = _strip_parens(c).rstrip(",").strip()
        return "auth" if c and (ID_RX.match(c) or (RULE_CITE_RX.match(c) and not _rule_prose(c))) else ""
    if c[:1] in "Ii" and ID_RX.match(c):
        return "auth"         # "Id. at (c)(5)": the pin is in parentheses
    c = _strip_parens(c)
    h = _HISTORY_RX.search(c)
    if h and _SOURCE_SAYS_RX.search(c, h.end()):
        h = None              # "28 U.S.C. § 1441(a), as amended, currently states: “...”": a sentence about the statute
    if h:
        got = _cite_body(_strip_parens(c[:h.start()].strip()))
        if got:
            return got
        # the history can stand before the reporter (Louisiana's form: "Burke v. Lafayette Ins. Co., 2011-0755 (La. App.
        # 4 Cir. 4/18/12), writ denied, 2012-1104 (La. 9/12/12), 98 So. 3d 312")
    got = _cite_body(c)
    if not got:
        q = _CITING_RX.search(c)
        if q and _cite_body(_strip_parens(c[:q.start()].strip())) == "auth" and _cite_body(c[q.end():]) == "auth":
            return "auth"
    return got


def _cite_body(c: str) -> str:
    """'auth' | 'record' | '' for a clause without its signal, parentheticals, and history."""
    c = c.rstrip(",").strip()
    if not c:
        return ""
    if ID_RX.match(c):
        return "auth"
    if RECORD_SENT_RX.match(c):
        return "record"
    if RULE_CITE_RX.match(c):
        return "" if _rule_prose(c) else "auth"
    if "§" in c and _treatise(c):
        return "auth"
    m = CITE_RX.search(c) or WL_RX.search(c)
    if not m:
        return ""
    head, tail = c[:m.start()], c[m.end():]
    for _ in range(4):
        p = _PARALLEL_RX.match(tail)
        if not p:
            break
        tail = tail[p.end():]
    if tail.strip() and not _PIN_TAIL_RX.fullmatch(tail):
        return ""
    head = _DOCKET_RX.sub(",", head).rstrip()
    if not head and m.re is CITE_RX:
        return "auth"         # a short form without the name ("688 F. Supp. 2d at 613.")
    if not head.endswith(",") and _ENTITY_END_RX.search(head) and _V_SPLIT_RX.search(head):
        head += ","
    if not head.endswith(","):
        return ""
    name = head[:-1].strip()
    if not name or len(name) > 200:
        return ""
    if _NAME_OK_RX.search(name):
        before_v = _V_SPLIT_RX.split(name, maxsplit=1)[0]
        if _PROSE_IN_NAME.search(before_v.replace("In re", "")) and not name.startswith(("In re", "Ex parte")):
            return ""
        if _prose_before_v(before_v):
            return ""
        return "auth"
    # a short form: "Iqbal, 556 U.S. at 678"; "Inclusive Communities Project, 920 F.3d 890"
    words = name.split()
    if len(words) <= 7 and all(w[:1].isupper() or w.lower() in SMALL_WORDS or w[:1] in "&(" or w[:1].isdigit() for w in words):
        return "auth"
    return ""


def cite_kind(s: str) -> str:
    """'auth' when the sentence is a citation sentence to authority, 'record' when it cites only the record, '' when it
    is a textual sentence."""
    got = _KIND_MEMO.get(s)
    if got is None:
        got = _cite_kind(s)
        if len(_KIND_MEMO) >= _MEMO_MAX:
            _KIND_MEMO.clear()
        _KIND_MEMO[s] = got
    return got


def _cite_kind(s: str) -> str:
    s = s.strip()
    if not s:
        return ""
    clauses = _split_clauses(s)
    kinds = [_cite_clause(c) for c in clauses]
    if not kinds or "" in kinds:
        gap = s.count("(") - s.count(")")
        if gap in (1, 2) and s.endswith(".") and len(s) < 600:
            # a parenthetical the court left open ("(citing Salazar v. Allstate Tex. Lloyd's, Inc., 455 F.3d 571, 575
            # (5th Cir. 2006).")
            return _cite_kind(s[:-1] + ")" * gap + ".")
        if gap in (-1, -2) and len(s) < 2000:
            # a parenthesis closed twice ("(E.D. La. Oct. 5, 1999) (Vance, J.)) (internal quotation marks omitted)")
            return _cite_kind(_drop_unopened(s))
        return ""
    return "auth" if "auth" in kinds else "record"


def _drop_unopened(s: str) -> str:
    """s without the closing parentheses that close nothing."""
    out, depth = [], 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            if not depth:
                continue
            depth -= 1
        out.append(ch)
    return "".join(out)


def split_units(text: str) -> list:
    """The paragraph cut into units: each textual sentence with the citation sentences that follow it. Joining the
    units with single spaces gives the text back."""
    units: list = []
    for s in sentences(text):
        if units and cite_kind(s):
            units[-1] = units[-1] + " " + s
        else:
            units.append(s)
    return units


# ------------------------------------------------------------------------------------------------ case terms

GENERIC_WORDS = {
    "united", "states", "state", "america", "american", "usa", "u.s.", "louisiana", "government", "city", "parish", "county",
    "board", "department", "dept", "secretary", "commissioner", "company", "companies", "corporation", "corp",
    "incorporated", "inc", "llc", "l.l.c.", "ltd", "limited", "lp", "llp", "l.p.", "p.c.", "co", "group", "services",
    "service", "systems", "holdings", "international", "general", "mutual", "fire", "casualty", "life", "health",
    "medical", "hospital", "center", "university", "school", "office", "sheriff", "police", "bank", "trust",
    "association", "partners", "partnership", "properties", "property", "development", "energy", "oil", "gas", "marine",
    "offshore", "transportation", "logistics", "construction", "management", "investments", "enterprises", "industries",
    "products", "technologies", "solutions", "global", "north", "south", "east", "west", "gulf", "coast", "new", "orleans",
    "jefferson", "saint", "st", "jr", "sr", "mr", "ms", "mrs", "dr", "the", "and", "of", "et", "al", "in", "re", "ex",
    "rel", "on", "behalf", "individually", "capacity", "official", "his", "her", "their", "its", "as", "for", "a", "an",
    "federal", "national", "insurance", "assurance", "indemnity", "surety", "underwriters", "lloyd", "lloyds", "london",
    "court", "district", "eastern", "western", "middle", "southern", "northern", "circuit", "fifth", "supreme", "judge",
    "plaintiff", "plaintiffs", "defendant", "defendants", "petitioner", "respondent", "intervenor", "claimant",
    "employee", "employees", "estate", "succession", "heirs", "children", "minor", "child", "son", "daughter", "wife",
    "husband", "versus", "vs", "v", "civil", "action", "no", "section", "mag", "magistrate", "unknown", "doe", "does",
    "de", "la", "le", "les", "du", "des", "del", "von", "van", "der",
    "john", "jane", "abc", "xyz", "other", "others", "certain", "various", "all", "persons", "person", "similarly",
    "situated", "through", "next", "friend", "tutor", "tutrix", "curator", "administrator", "executor", "trustee",
    "agency", "authority", "commission", "administration", "bureau", "division", "unit", "office", "council", "levee",
    "port", "harbor", "water", "sewerage", "public", "housing", "veterans", "affairs", "justice", "labor", "homeland",
    "security", "treasury", "revenue", "internal", "social", "commerce", "education", "safety", "corrections",
    "correctional", "prison", "jail", "center", "institute", "foundation", "church", "club", "union", "local", "workers",
    "home", "homes", "family", "financial", "capital", "credit", "mortgage", "loan", "savings", "federal", "republic",
    "kingdom", "france", "french", "town", "village", "road", "street", "highway", "realty", "real", "estate", "land",
    "lands", "vessel", "m/v", "barge", "tug", "rig", "platform", "inc.", "l.l.c", "et al.", "llc.", "co.", "corp.",
    "sheriffs", "parish's", "orleans's", "rule", "rules", "procedure", "act", "code", "law", "constitution", "amendment",
    "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh", "twelfth",
    "motion", "motions", "order", "orders", "reasons", "memorandum", "opinion", "ruling", "judgment", "re", "regarding",
}
_DEF_TERM_RX = re.compile(r"\(\s*(?:hereinafter\s+|collectively,?\s+|together,?\s+|individually,?\s+)?(?:the\s+|“the\s+|\"the\s+)?"
                          r"[“\"]\s*([^”\"()]{1,40}?)\s*[”\"]\s*\)")
_ROLE_NAME_RX = re.compile(r"\b(?:[Dd]efendants?|[Pp]laintiffs?|[Mm]ovants?|[Pp]etitioners?|[Rr]espondents?|[Ii]ntervenors?|"
                           r"[Cc]laimants?|[Tt]hird-[Pp]arty\s+[Dd]efendants?|[Cc]ounter-?[Dd]efendants?|[Cc]ross-?[Dd]efendants?|"
                           r"[Ii]nsurers?|[Ee]mployers?|[Dd]ebtors?|[Aa]ppellants?|[Aa]ppellees?|[Gg]arnishees?)\s+"
                           r"((?:[A-Z][\w.&'’\-]*|of|and|&|de|du|la|the)(?:\s+(?:[A-Z][\w.&'’\-]*|of|and|&|de|du|la|the)){0,6})")
_NOT_PARTY_DEF = re.compile(r"\b(?:Acts?|Codes?|Rules?|Statutes?|Amendments?|Laws?|Regulations?|Commission|Administration|Agency|"
                            r"Bureau|Department|Constitution|Court|Circuit|Procedure|Program|Fund|Plan|Treaty|Convention|"
                            r"Ordinance|Order|Report|Recommendation|Complaint|Petition|Motion|Memorandum|Opposition|Reply|"
                            r"Policy|Policies|Agreement|Contract|Lease|Doctrine|Clause|Provision|Standard|Guidelines?)\b")


def _name_terms(name: str) -> set:
    out = set()
    name = re.sub(r"\s+", " ", name.replace("’", "'")).strip(" ,.;:")
    name = re.sub(r"(?i)\b(?:et\s+al\.?|individually.*$|in\s+(?:his|her|their)\s+official\s+capacit.*$|d/b/a\b.*$)", "", name)
    toks = [_POSSESSIVE.sub("", w.strip(",.;:()\"“”'")) for w in name.split()]
    good = []
    for w in toks:
        if not w:
            continue
        lw = w.lower().strip("'")
        if lw in GENERIC_WORDS or len(lw) < 3 and not (w.isupper() and len(w) >= 2):
            continue
        if not re.search(r"[A-Za-z]", w):
            continue
        t = w if not w.isupper() or len(w) <= 4 else w.capitalize()
        if "-" in t and t.isupper() is False:
            t = "-".join(p.capitalize() if p.isupper() else p for p in t.split("-"))
        good.append(t)
        out.add(t)
        if "-" in t:
            # "Asante-Chioke": the ruling may use either part
            out.update(x for x in t.split("-") if len(x) >= 4 and x[0].isupper() and x.lower() not in GENERIC_WORDS)
    if len(good) >= 2:
        out.add(" ".join(good))
    return out


def case_terms(doc: Doc, title: str = "") -> set:
    """The case's party names and defined short names, from the caption, the title, and the opening, and the names
    the opening uses for the parties without a role word ("Walmart removed the case")."""
    return _case_terms(doc, title, actors=True)


def _case_terms(doc: Doc, title: str = "", actors: bool = False) -> set:
    """case_terms; without actors, the names the reader cuts sections by: a sentence that names a party in a judge's
    statement of the law ("Walmart may remove a case from state court ...", "Dollar General’s burden is a heavy one")
    does not end the standard's block, though the drafter leaves that sentence out."""
    terms: set = set()
    # caption: the lines before and after VERSUS, less the court, the action number, section, and judge
    side: list = []
    for line in doc.caption:
        s = line
        if re.match(r"^\s*(?:UNITED\s+STATES\s+DISTRICT\s+COURT|EASTERN\s+DISTRICT\s+OF\s+LOUISIANA)\s*$", s, re.I):
            continue
        s = re.sub(r"(?i)\*|§|\bCIVIL\s+ACTION\b.*$|\bNO\.?\s*:?\s*\d.*$|\bNUMBER\b.*$|\bSECTION\b.*$|\b(?:MAGISTRATE\s+)?JUDGE\b.*$|"
                   r"\bMAG\.\b.*$|\bDIVISION\b.*$|\bREF\b.*$", "", s)
        s = VERSUS_RE.sub("", s)
        if s.strip():
            side.append(s.strip())
    for s in side:
        if s.upper() == s:
            terms |= _name_terms(s)
    if title:
        for part in re.split(r"\s+v\.?\s+|\s+vs\.?\s+", title):
            terms |= _name_terms(part)
    # people named with a title anywhere in the ruling ("Deputy Hallmark", "Dr. Lee"), unless a case cited bears the name
    body = " ".join(p.text for p in doc.paras if p.kind == "p")
    titled = [m.group(1) for m in _TITLED_RX.finditer(body) if m.start() == 0 or not body[m.start() - 1].isalnum()]
    if titled:
        cited = set()
        for m in _CITED_NAME_RX.finditer(body):
            cited.update(m.group(1).split())
        for name in titled:
            if _TITLED_LAW_RX.search(name):
                continue        # "the Federal Officer Removal Statute": a statute's name, no officer's
            for w in name.split():
                if w not in cited and w.lower() not in GENERIC_WORDS:
                    terms.add(w)
    # the opening: names after a role word, and defined short names of parties
    opening = " ".join(p.text for p in doc.paras[:6] if p.kind == "p")[:5000]
    for m in _ROLE_NAME_RX.finditer(opening):
        nm = m.group(1)
        k = _POSS_IN_NAME.search(nm)       # "Plaintiff Gelishia Harris’s Title VII claims": the name ends at "’s"
        terms |= _name_terms(nm[:k.start()] if k else nm)
    for m in _DEF_TERM_RX.finditer(opening):
        term = m.group(1).strip()
        ref = opening[max(0, m.start() - 90): m.start()]
        if _DOC_TERM_RX.fullmatch(term) and not _NOT_DOC_TERM_RX.search(term):
            terms.add(term)     # the case's own instrument: (the “Arbitration Provision”), (the “Purchase Agreement”)
            continue
        if _NOT_PARTY_DEF.search(ref.split(",")[-1] if "," in ref else ref[-60:]) or _NOT_PARTY_DEF.search(term):
            continue
        if term.lower() in GENERIC_WORDS or len(term) < 2 or not (term[0].isupper() or term[0].isdigit()):
            continue
        # the name defined must be a party's: after a role word, a corporate name, or a name in the caption
        # ("premarket approval (“PMA”)" and "the LifeVest defibrillator (“LifeVest”)" define no party)
        last = re.findall(r"[\w.&'’\-]+", ref)
        if not last or not (last[-1][0].isupper() or last[-1][0].isdigit()):
            continue
        near = ref[-80:]
        if not (_ROLE_WORD_RX.search(near) or _CORP_END_RX.search(ref) or
                any(len(t) > 3 and t in near for t in terms)):
            continue
        terms.add(_POSSESSIVE.sub("", term))
    if actors:
        terms |= _actor_terms(opening, body)
    return {t for t in terms if len(t) >= 2 and t.lower() not in GENERIC_WORDS and (t[0].isupper() or t[0].isdigit())}


# a defined name of the case's own instrument: two to four capitalized words ending in the kind of instrument
_DOC_TERM_RX = re.compile(r"(?:[A-Z][\w’'\-]*\s+){1,3}(?:Provisions?|Clauses?|Agreements?|Contracts?|Subcontracts?|Polic(?:y|ies)|"
                          r"Leases?|Endorsements?|Exclusions?|Guarant(?:y|ies)|Charter(?:\s+Party)?|Releases?|Addend(?:um|a)|"
                          r"Warrant(?:y|ies)|Deeds?|Bonds?)")
_NOT_DOC_TERM_RX = re.compile(r"\b(?:Act|Code|Rules?|Convention|Constitution|Amendment|Treaty|Statute|Due|Commerce|Supremacy|"
                              r"Takings|Contracts\s+Clause|Establishment|Free|Equal|Federal|National|Model|Uniform|Standard)\b")
# a party the opening names only by the name it goes by ("Walmart removed the case", "Walmart fails to carry its
# heavy burden"): a capitalized name directly before a party's act, used at least three times in the ruling
ACTOR_NAMES = 60       # the names before a party's act that the opening is read for
_ACTOR_RX = re.compile(
    r"(?<![\w.&'’\-])([A-Z][\w&'’\-]{1,30}(?:\s+(?:(?:of|and|&)\s+)?[A-Z][\w&'’\-]{1,30}){0,3})\s+"
    r"(?:(?:also|then|later|now|subsequently|timely|thereafter|promptly|again|further)\s+)?"
    r"(?:removed|moves|moved|argues|argued|contends|contended|fails|failed|filed|seeks|sought|asserts|asserted|urges|"
    r"urged|opposes|opposed|responds|responded|sued|counters|countered|maintains|maintained|insists|insisted|"
    r"objected|requested|answered|insured|employed|hired|fired|terminated)\b")
_NOT_ACTOR = {
    "the", "this", "that", "these", "those", "it", "he", "she", "they", "we", "i", "his", "her", "their", "its", "our",
    "court", "courts", "circuit", "congress", "legislature", "judge", "justice", "magistrate", "clerk", "jury",
    "government", "state", "states", "commissioner", "secretary", "agency", "board", "panel", "trustee", "parties",
    "party", "plaintiff", "plaintiffs", "defendant", "defendants", "movant", "movants", "petitioner", "petitioners",
    "respondent", "respondents", "intervenor", "intervenors", "claimant", "claimants", "relator", "debtor", "appellant",
    "appellee", "counsel", "both", "each", "neither", "either", "all", "none", "no", "one", "two", "after", "before",
    "when", "while", "because", "although", "though", "since", "once", "if", "but", "and", "or", "yet", "so", "then",
    "here", "there", "thus", "accordingly", "therefore", "instead", "moreover", "further", "finally", "however", "in",
    "on", "at", "by", "for", "from", "with", "of", "as", "to", "an", "a", "rule", "section", "title", "count", "counts",
    "hurricane", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "mr", "ms",
    "mrs", "dr", "nor", "only", "even", "not", "every", "any", "some", "many", "most", "such", "who", "which", "what",
    "alj", "aljs", "foia", "erisa", "flsa", "ada", "adea", "fmla", "lhwca", "ocsla", "faa", "ftca", "lpla", "lutpa", "tcpa",
    "rico", "cercla", "cafa", "fca", "emtala", "nfip", "sfip", "osha", "nlra", "lmra", "fdcpa", "fcra", "tila", "respa",
    # agencies the law itself names ("Title VII requires that ... the EEOC must serve notice of the charge")
    "eeoc", "nlrb", "sec", "ftc", "irs", "hud", "fema", "dol", "doj", "epa", "fda", "fcc", "ssa", "uscis", "ice", "dhs",
    "cbp", "usace", "va", "dotd", "usda", "ferc", "cfpb", "fdic", "ntsb", "uspto", "opm", "mspb", "bia", "bop", "usps",
    "ins", "cms", "hhs", "fmcsa", "bsee", "boem", "mms", "uscg",
}


def _actor_terms(opening: str, body: str) -> set:
    out: set = set()
    spans = None
    tried: set = set()
    for m in _ACTOR_RX.finditer(opening):
        if m.group(1) in tried:
            continue
        tried.add(m.group(1))
        if len(tried) > ACTOR_NAMES:
            break           # (each name is looked for in the whole ruling)
        words = m.group(1).split()
        while words and words[0].lower().strip("’'") in _NOT_ACTOR:
            words = words[1:]
        if not words:
            continue
        found = _name_terms(_POSSESSIVE.sub("", " ".join(words)))
        found = {t for t in found if t not in out and not any(w.lower() in _NOT_ACTOR for w in t.split())}
        # a name is never written in lower case ("Motion for Summary Judgment filed by", "Remand", "Wage Payment")
        found = {t for t in found if not any(re.search(r"(?<![\w’'\-])" + re.escape(w.lower()) + r"(?![\w\-])", body)
                                             for w in t.split() if not w.islower())}
        if not found:
            continue
        if spans is None:
            spans = [(c.start(), c.end()) for c in _CITED_PAIR_RX.finditer(body)]    # in order, none overlapping
        for t in found:
            if _uses(t, body, spans) >= 3:
                out.add(t)
    return out


# a case name a ruling cites ("Allen v. Walmart Stores, L.L.C., 907 F.3d"), and a short cite ("Allen, 907 F.3d at")
_CITED_PAIR_RX = re.compile(r"(?<![\w.&'’\-])(?:[A-Z][\w.&'’\-]*\s+){1,6}v\.\s+(?:[A-Z][\w.&'’\-]*,?\s+){0,6}")
_SHORT_CITE_AFTER_RX = re.compile(r"['’]?s?,?\s{1,4}(?:\d|at\b|supra\b|id\b)")     # (bounded: linear in a run of spaces)


def _uses(term: str, body: str, spans: list) -> int:
    """How often the ruling uses the name in its own words: not in a case name it cites or a short cite."""
    n = 0
    starts = [a for a, _ in spans]
    for m in re.finditer(r"(?<![\w’'\-])" + re.escape(term) + r"(?![\w\-])", body):
        k = m.start()
        j = bisect.bisect_right(starts, k) - 1
        if (j >= 0 and k < spans[j][1]) or _SHORT_CITE_AFTER_RX.match(body, m.end()):
            continue
        n += 1
        if n >= 3:
            break
    return n


_POSSESSIVE = re.compile(r"['’]s?$")
_POSS_IN_NAME = re.compile(r"['’]s\b|(?<=s)['’](?=\s|$)")
_TITLED_RX = re.compile(r"(?:Deputy|Officer|Sergeant|Sgt\.|Lieutenant|Lt\.|Detective|Det\.|Trooper|Agent|Mr\.|Ms\.|Mrs\.|"
                        r"Dr\.|Captain|Capt\.|Warden|Nurse|Corporal|Cpl\.|Major|Colonel|Commander|Deputies|Officers)"
                        r"\s+((?:[A-Z][a-z]+(?:-[A-Z][a-z]+)?)(?:\s+[A-Z][a-z]+(?:-[A-Z][a-z]+)?)?)\b(?!\s+v\.)")
# a word of the name of a law after a title word ("the Federal Officer Removal Statute", "the Officer Safety Act")
_TITLED_LAW_RX = re.compile(r"\b(?:Removal|Statutes?|Acts?|Rules?|Clauses?|Doctrines?|Codes?|Amendments?|Jurisdiction|"
                            r"Immunity|Standards?|Privileges?|Exceptions?|Provisions?)\b")
_CITED_NAME_RX = re.compile(r"(?<![\w.&'’\-])((?:[A-Z][\w.&'’\-]*\s+){1,6})v\.\s")
_ROLE_WORD_RX = re.compile(r"(?i)\b(?:plaintiffs?|defendants?|movants?|petitioners?|respondents?|intervenors?|claimants?|"
                           r"relators?|debtors?|appellants?|appellees?|insurers?|employers?|third-party|counter-?defendants?|"
                           r"cross-?defendants?|garnishees?|decedent|her\s+husband|his\s+wife)\b")
_CORP_END_RX = re.compile(r"(?:\b(?:Inc|Corp|Co|Ltd|L\.L\.C|LLC|LLP|L\.P|LP|P\.C|N\.A|S\.A|PLC|GmbH)\.?|Corporation|Company|"
                          r"Incorporated|Group|Bank|Insurance|Partners|Association|Authority|University|Parish|City)['’]?s?\s*$")


# what follows "Accordingly, the Court" in a sentence that states a rule rather than the Court's ruling on the motion:
# a quotation of the rule ("Accordingly, the Court “must presume that a suit lies outside [its] limited jurisdiction,”"),
# the Court's power in general terms ("Accordingly, the Court may consider matters outside the pleadings", "can dismiss
# a claim under Rule 12(c) when"), or a standard of review for kinds of rulings ("reviews the bankruptcy court's
# conclusions of law de novo"; not "reviews the Order for clear error", the order on appeal)
_ACC_RULE = (r"[“\"]|(?:may|can)\s+(?:not\s+|only\s+|also\s+)?(?:consider|look|rely|review|take|dismiss\s+an?\s)|"
             r"reviews\b(?=[^.;]{0,60}?\b(?:conclusions?\s+of\s+law|legal\s+conclusions|findings\s+of\s+fact|"
             r"questions?\s+of\s+law))")
_HERE_RX = re.compile(r"^(?!Here,\s+Louisiana['’]s\s+long-arm\s+statute\b.{0,60}?\bextends\s+jurisdiction\b)(?:Here|Here,|In\s+this\s+case|(?:First|Second|Third|Next|Finally|Lastly),\s+the\s+Court\s+(?:considers|turns|addresses|finds|notes|examines|evaluates|"
                      r"analyzes|will|agrees|concludes|rejects|declines|is\s+(?:not\s+)?persuaded)\b|"
                      r"The\s+(?:issue|question|dispute)s?\s+(?:before|presented\s+to|for)\s+the\s+Court|This\s+(?:matter|motion)\b|Accordingly,?\s+(?:for\s+the|IT\s+IS|the\s+Court\s+(?!" + _ACC_RULE + r"))|For\s+(?:the|these)\s+(?:foregoing\s+)?reasons|This\s+(?:case|action|lawsuit|suit|dispute)\s|As\s+(?:noted|discussed|explained|stated|set\s+forth)\s+(?:above|earlier|previously|supra)|In\s+the\s+(?:instant|present)\s+(?:case|matter|action|motion)|In\s+this\s+"
                      r"(?:matter|action|lawsuit|instance)|In\s+(?:these|those|each\s+of\s+these|all\s+of\s+these)\s+(?:[\w-]+\s+){0,2}"
                      r"(?:cases|actions|matters|suits)|Applying\s+th(?:is|ese|ose)|In\s+applying|As\s+applied\s+here|"
                      r"Turning\s+to|With\s+(?:this|these)\s+(?:standard|principle)s?\s+in\s+mind)\b|"
                      r"\b(?:in\s+the\s+(?:instant|present|pending)\s+(?:case|matter|action|motion|suit|lawsuit)|"
                      r"the\s+case\s+(?:at\s+(?:bar|hand)|sub\s+judice)|"
                      r"(?-i:(?:[Tt]he|[Ii]ts|[Tt]his\s+Court['’]s)\s+(?:[Pp]rior|[Pp]revious|[Ee]arlier|[Oo]riginal|[Ii]nitial)\s+"
                      r"(?:Order|Ruling|Opinion|Judgment)\b|(?:[Tt]he|[Tt]his)\s+Court['’]s\s+(?:prior|previous|earlier)\s+"
                      r"(?:[Oo]rder|[Rr]uling|[Dd]ecision|[Oo]pinion|[Jj]udgment))|"
                      r"(?:the|this)\s+(?:instant|present|pending)\s+motion|in\s+this\s+(?:case|matter|action|lawsuit|litigation)|"
                      r"\bthis\s+(?:case|action|lawsuit|litigation)\b|IT\s+IS\s+(?:HEREBY\s+|FURTHER\s+)?ORDERED|\bSO\s+ORDERED\b|"
                      r"this\s+lawsuit|(?-i:(?:[Tt]he|[Ii]ts|[Tt]heir|[Hh]is|[Hh]er)\s+(?:(?:First|Second|Third|Fourth|Original)\s+)?"
                      r"(?:(?:Supplemental\s+and\s+)?Amended\s+)?(?:Complaint|Petition))\b|"
                      r"the\s+parties\s+(?!(?:(?<=whether\sthe\sparties\s)|(?<=finds\sthe\sparties\s))agreed\s+to\s+arbitrate\b)(?:agree|dispute|do\s+not\s+dispute|stipulate|argue|contend|invoke|assert|raise|cite|rely|"
                      r"seek|ask|submit|disagree)|the\s+Court\s+(?:first|now|next|then)\s+(?:considers|examines|evaluates|"
                      r"analyzes|addresses|turns)\b|the\s+Court\s+begins\s+(?:its|it|the)\s+analysis|"
                      r"(?-i:\b[Tt]he\s+(?:[A-Z][a-z]+\s+){0,3}(?:Agreement|Contract|Subcontract|Policy|Policies|Lease|Guaranty|"
                      r"Charter|Vessel|Premises|Property|Project|Facility|Plan|Note|Settlement)\b)|"
                      r"(?<!\bif\s)(?<!\bonce\s)(?<!\bwhen\s)(?<!\bunless\s)(?<!\bwhere\s)"
                      r"the\s+Court\s+(?:finds|found|concludes|concluded|agrees|disagrees|is\s+(?:not\s+)?persuaded|declines|"
                      r"need\s+not\s+(?:reach|address|decide|consider|determine)|"
                      r"will\s+(?:grant|deny|dismiss|address|consider\s+the)|will\s+not\s+(?:grant|allow|permit|dismiss)|"
                      r"therefore\s+(?:grants|denies|finds)|grants|denies|"
                      r"GRANTS|DENIES|holds\s+that\s+(?:Plaintiff|Defendant)|turns\s+to|addresses|now\s+(?:turns|considers|addresses))|"
                      r"above[- ]captioned|(?:Pending\s+|Presently\s+|Now\s+)?before\s+the\s+Court\s+(?:is|are)\b|"
                      r"It\s+is\s+(?:therefore\s+|hereby\s+|further\s+)?(?:ORDERED|RECOMMENDED)\b|"
                      r"this\s+Court\s+(?:finds|found|concludes|concluded|holds|agrees|declines|is\s+(?:not\s+)?persuaded|"
                      r"will\s+(?:grant|deny|dismiss))\b|(?:issues?|questions?|dispute|matter|motions?)\s+(?:now\s+|presently\s+)?"
                      r"(?:pending\s+)?before\s+the\s+(?-i:Court)\b|\b(?:inquiry|question|issue|dispute|analysis)\s+here\b|"
                      r"the\s+Court\s+(?:must|will|shall|should)\s+(?:now|next)\s+"
                      r"(?:consider|examine|evaluate|analyze|address|turn|determine)\b|"
                      r"(?-i:\b(?:[Tt]he|[Ii]ts|[Tt]his)\s+(?:\w+\s+)?Scheduling\s+Order\b)|"
                      r"\b(?:is|are)\s+(?:inapposite|distinguishable|unavailing|misplaced)\b|"
                      r"^The\s+(?:only|sole|remaining)\s+(?:disagreement|dispute|contested\s+issue)\b|"
                      r"^(?:Here,\s+)?[Tt]he\s+parties\s+(?:\w+ly\s+)?(?:incorporated|agreed|entered|signed|executed|stipulated|"
                      r"consented|chose|selected|adopted|exchanged|negotiated)\b|"
                      r"^The\s+(?:petition|complaint|amended\s+complaint|counterclaim)\s+(?:alleges|alleged|asserts|asserted|avers|averred)\b|"
                      r"(?-i:\b[Tt]he\s+Court\s+(?:previously\s+|already\s+|thus\s+|has\s+(?:already\s+|previously\s+)?)?(?:exercised|possesses\s+(?:federal\s+|subject[- ]matter\s+|"
                      r"original\s+|supplemental\s+|diversity\s+)+jurisdiction\s+over|dismissed|granted|denied|ordered|stayed|entered|issued|conducted|received|held\s+a)\b)|"
                      r"\b(?:cited|relied\s+(?:up)?on|invoked|raised|advanced|briefed|urged)\s+by\s+(?:the\s+|both\s+|all\s+|"
                      r"either\s+)?(?:Plaintiffs?|Defendants?|Movants?|Petitioners?|Respondents?|parties|party|Government)\b|"
                      r"^According\s+to\s+(?:the\s+)?(?:Plaintiffs?|Defendants?|Movants?|Petitioners?|Respondents?|"
                      r"Intervenors?|Claimants?|Government|parties|(?:Third-Party\s+)?(?:Plaintiffs?|Defendants?))\b|"
                      r"^(?:There\s+is\s+no\s+(?:genuine\s+)?(?:dispute|disagreement|question|doubt)|It\s+is\s+(?:undisputed|"
                      r"uncontested|not\s+disputed)|No\s+party\s+(?:disputes|contests|argues))\s+(?:here\s+)?that\b)",
                      re.I)
_NEW_VERBS = (r"objects?|objected|restates?|restated|rehash(?:es|ed)?|reasons|reasoned|refers?\s+to|referred\s+to|makes?\s+no|made\s+no|"
              r"provides?\s+no|provided\s+no|challenges?|challenged|complains?|complained|suggests?|suggested|"
              r"invokes?|invoked|raises?|raised|agrees?|agreed|disagrees?|disagreed|emphasizes?|emphasized|"
              r"characterizes?|characterized|re-?urges?|re-?urged|re-?asserts?|re-?asserted|repeats?|repeated|demands?|"
              r"demanded|believes?|believed|faults?|faulted|takes?\s+issue|took\s+issue|criticizes?|criticized|"
              r"purports?|purported|recites?|recited|describes?|described|")
# verbs a standard uses of a generic party ("once the movant demonstrates"), so only the capitalized role, which
# names a party to this case, takes them ("Movants have satisfied the first factor")
_SHOW_VERBS = (r"satisf(?:y|ies|ied)|establish(?:es|ed)?|shows|showed|demonstrates?|demonstrated|proves|proved|meets|met|"
               r"cannot|could\s+not|ha(?:s|ve|d)\s+(?:also\s+|now\s+|timely\s+|properly\s+|not\s+)?(?:satisfied|established|shown|demonstrated|"
               r"proven|proved|met|presented|offered|produced|alleged|pleaded|pled|argued|asserted|identified|pointed|filed|moved|"
               r"sought|submitted|attached|provided|stated|made|raised|cited|conceded|admitted)|")
_PARTY_ACT_RX = re.compile(
    r"(?:\b(?:Plaintiffs?|Defendants?|Movants?|Petitioners?|Respondents?|Intervenors?|Claimants?|Relators?|Debtors?|"
    r"Third-Party\s+Defendants?|Counter-?Defendants?|Cross-?Defendants?|Appellants?|Appellees?)(?:['’]s?)?"
    r"|\bthe\s+(?:Government|Plaintiffs?|Defendants?|United\s+States|Movants?)|\b(?:the\s+)?(?:plaintiffs?|defendants?|movants?|"
    r"petitioners?|government)\s+(?=(?:also\s+|further\s+|now\s+|instead\s+|then\s+|again\s+)?(?:argue|argues|argued|contends?|"
    r"contended|alleges|alleged|asserts?|asserted|maintains?|maintained|claims|claimed|seeks?|sought|moves|moved|filed|"
    r"responds?|responded|replies|replied|opposes|opposed|requests?|requested|urges?|urged|submits?|submitted|avers?|"
    r"averred|concedes?|conceded|insists?|insisted|counters?|countered|asks?|asked|relies|relied|cites?|cited|points?|"
    r"pointed|notes|noted|acknowledges?|acknowledged|admits?|admitted|denies|denied|disputes?|disputed|did\s+not|does\s+not|"
    r"has\s+not|have\s+not|had\s+not|do\s+not|fails?|failed|presents?|presented|offers?|offered|attaches|attached|"
    r"identifies|identified|brings?|brought|sued|removed|testified|stated|explains|explained|" + _NEW_VERBS +
    r"ha(?:s|ve)\s+(?:moved|filed|sought|argued|asserted|alleged|requested|asked|objected|responded|replied|opposed|"
    r"conceded|admitted)|was|were|is\s+not|are\s+not)\b))"
    r"\s*(?:also\s+|further\s+|now\s+|instead\s+|then\s+|again\s+|first\s+|next\s+|nevertheless\s+|however,?\s+|"
    r"essentially\s+|merely\s+|simply\s+|only\s+|apparently\s+|specifically\s+|primarily\s+|alternatively\s+|"
    r"additionally\s+|likewise\s+|similarly\s+|repeatedly\s+|subsequently\s+|later\s+|previously\s+|initially\s+|"
    r"ultimately\s+|still\s+|readily\s+|clearly\s+|plainly\s+|easily\s+|sufficiently\s+|adequately\s+|"
    r"properly\s+|timely\s+|otherwise\s+|correctly\s+|incorrectly\s+|mistakenly\s+|erroneously\s+)?"
    r"(?:argue|argues|argued|contends?|contended|alleges|alleged|asserts?|asserted|maintains?|maintained|claims|claimed|"
    r"seeks?|sought|moves|moved|filed|responds?|responded|replies|replied|opposes|opposed|requests?|requested|urges?|urged|"
    r"submits?|submitted|avers?|averred|concedes?|conceded|insists?|insisted|counters?|countered|asks?|asked|relies|relied|"
    r"cites?|cited|points?|pointed|notes|noted|acknowledges?|acknowledged|admits?|admitted|denies|denied|disputes?|"
    r"disputed|did\s+not|does\s+not|do\s+not|has\s+not|have\s+not|had\s+not|fails?|failed|presents?|presented|offers?|"
    r"offered|attaches|attached|identifies|identified|brings?|brought|sued|removed|testified|stated|explains|explained|"
    + _NEW_VERBS + _SHOW_VERBS +
    r"motion|complaint|petition|claims?\b|allegations|opposition|reply|memorandum|brief|arguments?|contentions?|experts?|"
    r"counsel|requests?|position|theory|employment|policy)\b")
# a party's own claim, motion, or filing named by the capitalized role ("Both of Plaintiff’s § 1983 claims ...")
_ROLE_POSS_NOUN_RX = re.compile(
    r"(?<![A-Za-z-])(?:Plaintiff|Defendant|Movant|Petitioner|Respondent|Intervenor|Claimant|Relator|Debtor|Appellant|"
    r"Appellee)s?['’]s?\s+(?:[^\s.;:]+\s+){0,3}?(?:claims?|complaints?|petitions?|motions?|allegations?|objections?|arguments?|"
    r"oppositions?|repl(?:y|ies)|briefs?|memorand(?:um|a)|requests?|suits?|lawsuits?|theor(?:y|ies)|contentions?|counsel|"
    r"injur(?:y|ies)|damages|filings?|submissions?|responses?|deposition|testimony|reports?|evidence|exhibits?|"
    r"declarations?|affidavits?|subpoenas?|interrogator(?:y|ies)|disclosures?|notices?|witnesses|amendments?|"
    r"demands?|proposed|standing)\b")
_HOURS_RX = re.compile(r"\d\s?(?:hours|hrs)\b")
_NUM_DATE_RX = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")
# a sentence that opens on the case's own factor, theory, or order ("This factor is not relevant", "His theory ...")
_OPENS_ON_CASE_RX = re.compile(
    r"\A\s*(?:(?:This|That)\s+(?:factor|prong|element|requirement|consideration)\s+(?:is|weighs|favors|does|cuts|supports|"
    r"has\s+been|was)\b|(?:His|Her|Their)\s+(?:\w+\s+)?(?:theory|claims?|arguments?|complaint|motion|position|"
    r"contentions?|allegations?|reliance|suit|lawsuit|petition|request)\b)")
# "plaintiff’s motion" with no article before it names this plaintiff's motion
_LOW_ROLE_POSS_RX = re.compile(
    r"(?-i:(?<![A-Za-z-])(?:plaintiff|defendant|movant|petitioner|respondent)s?['’]s?)\s+(?:[^\s.;:]+\s+){0,2}?(?:motion|complaint|"
    r"petition|claims?|allegations|objections?|arguments?|opposition|reply|counsel|request)\b")
_LOW_ROLE_ACT_RX = re.compile(
    r"(?-i:(?<![A-Za-z-])(?:plaintiff|defendant|movant|petitioner|respondent)s?)\s+(?:also\s+|further\s+|now\s+)?"
    r"(?:could\s+not|cannot|ha(?:s|ve)\s+(?:not|failed|moved|filed|sought|argued|asserted|alleged|requested)|did\s+not|"
    r"does\s+not|do\s+not|failed|fails|argues|argued|contends|contended|asserts|asserted|alleges|alleged|maintains|"
    r"seeks|sought|filed|moved|moves|is\s+proceeding|was|were)\b")
_ARTICLE_BEFORE_RX = re.compile(r"(?i)\b(?:a|an|the|any|each|every|no|such|whose|if|when|where|whether|that|of)\s+"
                                r"(?:[\w-]+\s+){0,2}$")
# the Court's holding on the motion ("Thus, permissive intervention is improper.", "Accordingly, a Rule 59(e) analysis
# is applicable.")
_HOLDING_RX = re.compile(r"\A\s*(?:Thus|Accordingly|Therefore|Consequently|As\s+such|Hence|For\s+these\s+reasons),?\s+[^.;:]{0,80}?"
                         r"\b(?:(?:is|are|was|were)\s+(?:not\s+)?(?:improper|proper|warranted|unwarranted|appropriate|"
                         r"inappropriate|granted|denied|dismissed|moot|timely|untimely|satisfied|met|premature|applicable|"
                         r"inapplicable)|(?:applies|governs|controls)(?:\s+here)?)\.?[”’\"]?\s*$")
# a test applied to this case at the head of a sentence ("Step two is satisfied because the Arbitration Provision
# contains a valid delegation clause.", "All three requirements are met here."); "where", "when", or "if" after
# "satisfied" states the test itself
_MET_HERE_RX = re.compile(r"(?:\A|(?<=[.!?]\s))\s*(?:[\w§'’.,-]+\s+){0,8}?(?:is|are|was|were|has\s+been|have\s+been)\s+"
                          r"(?:also\s+|thus\s+|therefore\s+|clearly\s+|plainly\s+|easily\s+|readily\s+|not\s+)?"
                          r"(?:satisfied|met)\s+(?:here\b|because\b|since\b|in\s+this\s+case\b)")
# an element of a test the ruling lists by number: "(2) the movant presents newly discovered evidence" reads
# "law,   the movant presents" once the numbers are out
_ENUM_BEFORE_RX = re.compile(r"(?:[,;:]|\b(?:and|or))\s{2,}$")
_PREP_BEFORE_RX = re.compile(r"\b(?:over|against|to|from|with|by|for|on|upon|of|toward|between|into|about)\s+$")
# a relative clause naming a role inside a rule ("the threatened harm to the party whom the movant seeks to enjoin",
# "the threatened harm to the party the plaintiff seeks to enjoin"): the role is the rule's, not this case's party
_REL_BEFORE_RX = re.compile(r"\b(?:whom|(?:the|a|any)\s+(?:party|parties|person|persons))\s+$")
# a named party (or its counsel) arguing ("Jones does not assert a claim ...", "ACBL contends ...")
_NAME_ACT_RX = re.compile(
    r"(?-i:(?<![\w.])(?!(?:The|This|That|These|Those|It|He|She|They|We|Court|Courts|Circuit|Congress|Legislature|Rule|"
    r"Rules|Article|Section|Code|Act|Statute|Constitution|Amendment|Supreme|District|Judge|Justice|Plaintiffs?|"
    r"Defendants?|Movants?|Petitioners?|Respondents?|Government|Commissioner|Secretary|Agency|Board|Panel|Opinion|"
    r"Restatement|Louisiana|Texas|Mississippi|Federal|Title|Chapter|Section|Count|Counts|Each|Every|Neither|Either|"
    r"Such|Any|No|One|Both|Only)\b)[A-Z][A-Za-z&'’-]{1,30}(?:\s+[A-Z][A-Za-z&'’-]{1,30}){0,2})\s+(?:also\s+|further\s+|now\s+)?"
    r"(?:argues|contends|asserts|maintains|alleges|avers|insists|urges|counters|responds|replies|objects|concedes|"
    r"seeks|moves|requests|submits|(?:does|did)\s+not\s+(?:argue|contend|assert|allege|dispute|deny|explain|"
    r"identify|cite|offer|seek|show)|is\s+(?:not\s+)?entitled)\b")
# a pronoun standing for a party at the head of a sentence ("They contend that evidence about the trailer ...")
_PRON_ACT_RX = re.compile(
    r"(?:^|(?<=[.;:!?]\s))(?:(?:But|And|Yet|However,|Instead,|Rather,|Still,)\s+(?:they|he|she)|They|He|She)\s+"
    r"(?:also\s+|further\s+|next\s+|then\s+|again\s+|instead\s+|merely\s+|simply\s+|only\s+|essentially\s+|"
    r"repeatedly\s+|now\s+|still\s+)?"
    r"(?:argue|argues|argued|contend|contends|contended|assert|asserts|asserted|maintain|maintains|maintained|insist|"
    r"insists|insisted|aver|avers|averred|counter|counters|countered|respond|responds|responded|reply|replies|replied|"
    r"urge|urges|urged|allege|alleges|alleged|concede|concedes|conceded|seek|seeks|sought|relies|relied|cites|cited|"
    r"do\s+not\s+explain|does\s+not\s+explain|did\s+not\s+explain|fail(?:s|ed)?\s+to\s+(?:explain|show|identify|cite|"
    r"allege|address|demonstrate)|" + _NEW_VERBS.rstrip("|") + r")\b")
_DET_BEFORE_RX = re.compile(r"\b(?:a|an|any|each|every|no|such)\s+(?:[\w-]+\s+)?$", re.I)
_COND_BEFORE_RX = re.compile(r"\b(?:if|when|where|whether|unless|once|until|because\s+a|that\s+a|a|any|every|each|no)\s+(?:\w+\s+){0,2}$", re.I)
_DATE_RX = re.compile(r"\b(?:On|on|In|in|By|by|Since|since|Until|until|From|from|after|before|than|THAN)\s+(?:January|February|March|"
                      r"April|May|June|July|August|September|October|November|December|JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|"
                      r"JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER)\s+\d{1,2},\s+\d{4}")   # "filed no later than JULY 9, 2026"
# a sentence that opens on a month and year narrates the litigation or a precedent's facts ("In March 2022, Judge
# Vance stayed a related matter ...", "However, in October 2023, the Fifth Circuit ..."); a year alone opens the
# history of a rule as often ("In 2010, Rule 26(a)(2)(C) was added"), and so does an amendment with its month
_MONTH_OPEN_RX = re.compile(r"\A\s*(?:(?:However|Also|Then|Later|Subsequently|Thereafter|Next|Finally|Recently|Most\s+recently|"
                            r"Similarly|Likewise|But|And|Again|Meanwhile|Earlier),?\s+)?(?:[Ii]n|[Bb]y|[Ii]n\s+early|[Ii]n\s+late|"
                            r"[Ii]n\s+mid-)\s*(?:January|February|March|April|May|June|July|August|September|October|November|"
                            r"December)\s+(?:of\s+)?(?:19|20)\d\d\b")
_AMENDMENT_RX = re.compile(r"(?i)\b(?:amend\w*|took\s+effect|t[ao]kes?\s+effect|became\s+effective|effective|enact\w*|"
                           r"promulgat\w*|revis\w*|codif\w*)\b")
_QUOTED_RX = re.compile(r"“[^“”]{0,600}”|\"[^\"]{0,600}\"")
_PAREN_RX = re.compile(r"\([^()]{0,400}\)")

# the Court's analysis: a finding that opens on a count ("First, the new evidence is not “newly discovered” ...") and
# a supposition about what the Court might do ("even were the Court to consider the evidence now proffered ...")
_COUNT_FINDING_RX = re.compile(r"\A\s*(?:First|Second|Third|Fourth|Fifth|Finally|Next|Moreover|Further|Additionally|Also),?\s+"
                               r"(?:and\s+(?:more|most)\s+importantly,\s+)?the\s+(?:[\w-]+\s+){0,2}(?:evidence|motion|"
                               r"argument|arguments|claims?|complaint|allegations?|record|facts?|testimony|documents?|exhibits?|"
                               r"affidavits?|declarations?|reports?|petition|filing|request)\s+(?:is|are|was|were|does|do|did)\s+not\b")
_SUPPOSE_RX = re.compile(r"\b[Ee]ven\s+(?:if|were|assuming|though|had)\s+(?:the|this)\s+Court\s+(?:(?:were|was|had)\s+)?(?:to\s+)?"
                         r"(?:consider|considered|accept|accepted|assume|assumed|finds?|found|agrees?|agreed|credit|credited|"
                         r"concludes?|concluded|holds?|grants?|denies|"
                         r"grant|granted|construe|construed|treat|treated|read|reach|reached)\b")
# what this case's magistrate judge did ("Magistrate Judge Dana Douglas issued a Report and Recommendation", "the
# Magistrate Judge notes that plaintiff ..."); a standard writes of "a magistrate judge"
_MJ_ACT_RX = re.compile(r"\b(?:Magistrate\s+Judge\s+[A-Z][a-z]+(?:\s+[A-Z]\.)?(?:\s+[A-Z][a-z]+){0,2}|[Tt]he\s+Magistrate\s+Judge)\s+"
                        r"(?:also\s+|further\s+|correctly\s+|properly\s+)?(?:issued|recommended|recommends|found|finds|"
                        r"concluded|concludes|noted|notes|determined|determines|reasoned|explained|granted|denied|ordered|"
                        r"held)\b")
# the Court's own handling of this motion ("Although this issue has not been raised by any party, ...", "the court will
# treat this matter as one for summary judgment"), the Court's answer to an argument ("The analogy falls short.",
# "This argument is without merit."), and a concession in the analysis ("True, courts in this circuit have ...")
_COURT_HERE_RX = re.compile(
    r"(?i:\b(?:has|have)\s+not\s+been\s+raised\s+by\s+(?:any|either|the)\s+part|\bneither\s+party\s+(?:has\s+)?raised\b|"
    r"\bno\s+party\s+(?:has\s+)?raised\b|\b(?:will|shall)\s+(?:treat|construe|convert|consider)\s+(?:this|the\s+(?:instant|"
    r"present|pending))\s+(?:matter|motion|case)\b|"
    r"\bin\s+light\s+of\s+the\s+Court['’]s\s+(?:weighing|analysis|findings?|conclusion|determination|ruling)\b)|"
    r"\A\s*(?:True,\s|(?:The|This|That|Such\s+an?)\s+(?:analogy|argument|contention|comparison|reasoning|position|reading|"
    r"interpretation)\s+(?:falls?|fails?|misses|lacks|is\s+(?:unpersuasive|misplaced|without\s+merit|meritless|flawed)))")
# a day of this case's calendar ("the District Director’s December 3, 2024 supplemental compensation order"); the
# effective date of a rule or statute is the law's ("after its effective date of April 24, 1996")
_FULL_DATE_RX = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+"
                           r"\d{1,2},\s+(?:19|20)\d\d\b")
_TITLE_OF_RX = re.compile(r"[A-Z][a-z]+\s+of\s+$")


def _case_date(prose: str) -> bool:
    """Does the sentence name a day of this case's calendar (not a rule's effective date, not the date in a title
    such as "the Convention on the Recognition and Enforcement of Foreign Arbitral Awards of June 10, 1958")?"""
    if _AMENDMENT_RX.search(prose):
        return False
    return any(not _TITLE_OF_RX.search(prose[max(0, m.start() - 30): m.start()]) for m in _FULL_DATE_RX.finditer(prose))


# a record cite set in parentheses after the sentence, as some judges cite the docket ("(Id. at 12).")
_RECORD_ID_RX = re.compile(r"\((?:Id|id)\.(?:,?\s+at\s+\d[\d\-–,\s]*)?\)")


def _prose(unit: str) -> str:
    """The unit without its citation sentences, parentheticals, quotations, and citations."""
    parts = [s for s in sentences(unit) if not cite_kind(s)]
    t = " ".join(parts)
    for _ in range(3):
        t2 = _PAREN_RX.sub(" ", t)
        if t2 == t:
            break
        t = t2
    t = _QUOTED_RX.sub(" “…” ", t)
    # inline citations: a case name with its cite
    if " v. " in t:
        t = _INLINE_CITE_RX.sub(" ", t)
    return t


_INLINE_CITE_RX = re.compile(r"(?<![\w.&'’\-])[A-Z][\w.&'’\-]*(?:\s+[\w.&'’\-]+){0,10}?\s+v\.\s+[\w.&'’\-]+(?:\s+[\w.&'’\-]+){0,10}?,\s+\d{1,4}\s+"
                             r"[A-Z][\w. ]{0,14}\s\d+")


_ACCENTED = re.compile(r"[\u00c0-\u024f\u1e00-\u1eff]")


def _fold(s: str) -> str:
    """s without accents ("Lycée Français" -> "Lycee Francais"), since a caption in capitals often drops them."""
    if s.isascii() or not _ACCENTED.search(s):
        return s
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


class _MemoTerms(set):
    """A ruling's case terms with a memo of is_specific's answers for them (standard_blocks asks about the same
    units many times)."""
    __slots__ = ("memo",)

    def __init__(self, items=()):
        super().__init__(items)
        self.memo = {}


def is_specific(unit_text: str, terms: set) -> bool:
    """Does the unit state something about this case (a party's argument, an allegation, what happened, this case's
    record) rather than a general statement of law? Role words alone ("the plaintiff must plead") do not make it so."""
    memo = getattr(terms, "memo", None)
    if memo is not None:
        got = memo.get(unit_text)
        if got is None:
            got = memo[unit_text] = _is_specific(unit_text, terms)
        return got
    return _is_specific(unit_text, terms)


# an aside that names this case's party inside a statement of a rule: "—in this case, the Plaintiff—", "—here,
# Defendant Meunier—", "(here, Bufkin)". The rule around it is general; is_specific reads the unit without it, and
# Unit.aside gives its place so a draft can take it out (strip_asides). A date, a number, or a thing ("—here, two
# seconds—", "—here, the original petition—") is no party and stays.
_ASIDE_HEAD = r"(?i:in\s+this\s+case|here|in\s+the\s+(?:instant|present)\s+(?:case|matter|action|motion))"
_ASIDE_WHO = (r"(?:(?:the\s+)?(?:[Pp]laintiffs?|[Dd]efendants?|[Mm]ovants?|[Pp]etitioners?|[Rr]espondents?|[Cc]laimants?|"
              r"[Ii]ntervenors?|(?:removing|moving|non-?moving|opposing)\s+part(?:y|ies)|[Gg]overnment)"
              r"(?:\s+[A-Z][\w.&'’-]*(?:\s+[A-Z][\w.&'’-]*){0,3})?|"
              r"[A-Z][\w.&'’-]*(?:\s+(?:of\s+|and\s+|&\s+)?[A-Z][\w.&'’-]*){0,3})")
_ASIDE_RX = re.compile(r"(?:—|–|--)\s?" + _ASIDE_HEAD + r",?\s+" + _ASIDE_WHO + r"\s?(?:—|–|--)|"
                       r"\(" + _ASIDE_HEAD + r",?\s+" + _ASIDE_WHO + r"\)")


def aside_spans(text: str) -> tuple:
    """(start, end) of each aside in text that names this case's party (see _ASIDE_RX)."""
    if "here" not in text and "case" not in text and "Here" not in text:
        return ()
    return tuple(m.span() for m in _ASIDE_RX.finditer(text))


def strip_asides(text: str, spans: tuple | None = None, wide: bool = False) -> str:
    """text without its asides naming this case's party ("The proponent of federal court jurisdiction—in this case,
    the Plaintiff—bears the burden" reads "The proponent of federal court jurisdiction bears the burden"). spans
    defaults to aside_spans(text).

    wide: every aside that speaks of the case before the court alone (case_asides(): the asides above, "—as here—",
    and those set off by commas, ", as here,", ", as Harrison will here,"), each only where the sentence left reads
    as a sentence (_cut_reads()); a quotation the judge broke off for the aside runs on without it ("the nonmovant”—here,
    Pittman—“and draw[s]" reads "the nonmovant and draw[s]") when the quotation goes on in lower case, and else the
    aside stays (the judge may have taken the quotation up past words it skips: "forum,” as Plaintiff did here,
    “§ 1404(a) transfer", where Atlantic Marine reads "forum, a § 1404(a) transfer"). The drafter's text of a sentence the judge otherwise states
    in general terms (scripts/legal_standard.py cut_asides())."""
    if wide:
        out, pos, n = [], 0, len(text)
        for a, b, kind, q1, q2 in case_asides(text):          # in order, none overlapping
            if a < pos:
                continue
            ctx, r = text[max(pos, a - 200):a], b
            while r < n and text[r] in " \t\n":
                r += 1
            if kind == "comma":
                if q1 and q2 and not text[r:r + 1].islower():
                    continue        # a quotation taken up again past words it skips ("forum,” as here, “§ 1404(a)")
                # ", as here, the" -> " the"; "When, as here, the" -> "When the"; "trial,” as Plaintiff does here, “the" -> "trial, the"
                word = re.search(r"([A-Za-z]+)\W*$", ctx[-60:])
                keep = q1 or not (word and word.group(1).lower() in _CUT_DROP_COMMA)
                head = text[pos:a] + ("," if keep else "") + ("" if q1 and q2 else q1) + " " + ("" if q1 and q2 else q2)
            else:
                head = text[pos:a].rstrip()
                if head.endswith("”") and text[r:r + 1] == "“":
                    if not text[r + 1:r + 2].islower():
                        continue
                    head, r = head[:-1].rstrip(), r + 1
                head += "" if r >= n or text[r] in ",.;:)]”’" else " "
            if _cut_reads(ctx, text[r:r + 200]):
                out.append(head)
                pos = r
        out.append(text[pos:])
        return "".join(out)
    spans = aside_spans(text) if spans is None else spans
    for a, b in sorted(spans, reverse=True):
        left, right = text[:a].rstrip(), text[b:].lstrip()
        text = left + ("" if not right or right[0] in ",.;:)]”’" else " ") + right
    return text


# The asides strip_asides(wide=True) takes out: those of _ASIDE_RX, "—as here—", "(as here)", and an aside set off by
# commas that speaks of the case before the court alone, the comma before it inside a quotation or not (", as here,",
# ", as is the case here,", ", as in this case,", ", as Harrison will here,", ",” as Plaintiff does on the asbestos
# exposure claims here, “"). A comma aside after a conjunction takes the conjunction's comma with it ("When, as here,
# the plaintiff" reads "When the plaintiff"); after a phrase, one comma stays ("To plead a Section 1983 claim, as
# Plaintiff does here, the moving party" reads "To plead a Section 1983 claim, the moving party").
_AS_HERE = r"(?:here|in\s+this\s+case|in\s+the\s+(?:instant|present)\s+(?:case|matter|action|motion))"
_CUT_WHO = (r"(?:the\s+)?(?:[Pp]laintiffs?|[Dd]efendants?|[Mm]ovants?|[Pp]etitioners?|[Rr]espondents?|[Cc]laimants?|[Ii]ntervenors?"
            r"|[A-Z][\w.&'’-]*(?:\s+(?:and\s+|&\s+|of\s+)?[A-Z][\w.&'’-]*){0,3})")
_CUT_COMMA_RX = re.compile(
    r",(”)?\s+as\s+(?:is\s+(?:the\s+case|true|so)\s+)?" + _AS_HERE + r"\s*,(\s*“)?"
    r"|,(”)?\s+as\s+" + _CUT_WHO + r"\s+(?:does|do|did|will|has|have|is|are|was|were|must|may|can|would|could|should)"
    r"(?:\s+[a-z][\w’'-]*){0,8}?\s+here\s*,(\s*“)?")
_CUT_DASH_RX = re.compile(r"(?:—|–|--)\s?as\s+here\s?(?:—|–|--)|\(as\s+here\)"
                          # "a counterclaim—or, here, a third-party petition—“is irrelevant"
                          r"|(?:—|–|--)\s?or,\s+here,\s+[^—–\n]{1,80}?\s?(?:—|–|--)")
_CUT_DROP_COMMA = frozenset("when whenever where wherever if or and but because although though unless while since until once whether".split())


def case_asides(text: str) -> list:
    """[(start, end, kind, quote before, quote after)] of each aside in text that speaks of the case before the court
    alone (strip_asides(wide=True)); kind "dash" (a dash or a parenthesis on each side) or "comma"."""
    if "here" not in text and "case" not in text and "Here" not in text:
        return []
    out = [(a, b, "dash", "", "") for a, b in aside_spans(text)]
    out += [(m.start(), m.end(), "dash", "", "") for m in _CUT_DASH_RX.finditer(text)]
    for m in _CUT_COMMA_RX.finditer(text):
        q1, q2 = (m.group(1) or m.group(3) or ""), (m.group(2) or m.group(4) or "").strip()
        out.append((m.start(), m.end(), "comma", q1, q2))
    out.sort()
    keep, end = [], -1
    for x in out:                       # overlapping finds: the first
        if x[0] >= end:
            keep.append(x)
            end = x[1]
    return keep


def _cut_reads(left: str, right: str) -> bool:
    """The sentence left after an aside is cut reads as a sentence: a word before the aside, a word or the sentence's
    end after it (a clause of three words or more before the end), and four words or more in all. left and right are
    the text on each side of the aside (up to 200 characters)."""
    lw = re.findall(r"[A-Za-z]+", left)
    r = right.lstrip(" “\"‘'([")
    if not lw:
        return False
    if not r or r[0] in ".;:)]”’":
        if len(lw) < 3:
            return False
    elif not r[0].isalnum() and r[0] not in "§$":
        return False
    return len(lw) + len(re.findall(r"[A-Za-z]+", right)) >= 4


def _is_specific(unit_text: str, terms: set) -> bool:
    # (each test alone makes the unit specific; the cheap ones go first)
    unit_text = strip_asides(unit_text)
    if RECORD_RX.search(unit_text) or _RECORD_ID_RX.search(unit_text):
        return True
    prose = _prose(unit_text)
    if not prose.strip():
        return False
    if _MJ_ACT_RX.search(prose) or _COURT_HERE_RX.search(prose) or _case_date(prose):
        return True
    if terms:
        folded = _fold(prose).replace("’", "'").replace("‘", "'")
        for t in terms:
            t = _fold(t).replace("’", "'").replace("‘", "'")
            if t in folded:
                k = folded.find(t)
                while k >= 0:
                    a = folded[k - 1: k] if k else ""
                    b = folded[k + len(t): k + len(t) + 1]
                    if b == "s" and not folded[k + len(t) + 1: k + len(t) + 2].isalnum():
                        b = ""          # "the O’Connors"
                    if not (a.isalnum() or b.isalnum()):
                        return True
                    k = folded.find(t, k + 1)
    for m in _PARTY_ACT_RX.finditer(prose):
        before = prose[max(0, m.start() - 40): m.start()]
        if _COND_BEFORE_RX.search(before) and not (m.group(0)[:1].isupper() and not m.group(0).startswith("The") and
                                                    not _DET_BEFORE_RX.search(before)):
            continue        # "where a plaintiff alleges", not "where Plaintiff argues"
        if m.group(0)[:1].islower() and (_ENUM_BEFORE_RX.search(before) or _PREP_BEFORE_RX.search(before) or
                                         _REL_BEFORE_RX.search(before)):
            continue        # "(2) the movant presents newly discovered evidence": an element of the test; "exercising
                            # personal jurisdiction over the defendant does not offend ...": the party is an object;
                            # "the party whom the movant seeks to enjoin": a role in the rule
        return True
    for m in _ROLE_POSS_NOUN_RX.finditer(prose):
        if not _COND_BEFORE_RX.search(prose[max(0, m.start() - 40): m.start()]):
            return True
    if _HOURS_RX.search(prose):
        return True             # hours billed on a fee motion
    if _NAME_ACT_RX.search(prose) or _HOLDING_RX.match(prose) or _NUM_DATE_RX.search(prose) or \
            _OPENS_ON_CASE_RX.match(prose) or _MET_HERE_RX.search(prose) or _COUNT_FINDING_RX.match(prose) or \
            _SUPPOSE_RX.search(prose):
        return True
    for rx in (_LOW_ROLE_POSS_RX, _LOW_ROLE_ACT_RX):
        for m in rx.finditer(prose):
            if not _ARTICLE_BEFORE_RX.search(prose[max(0, m.start() - 40): m.start()]):
                return True
    if _DATE_RX.search(prose):
        return True
    if _MONTH_OPEN_RX.match(prose) and not _AMENDMENT_RX.search(prose[:240]):
        return True
    if _PRON_ACT_RX.search(prose):
        return True
    return bool(_HERE_RX.search(prose))


# ------------------------------------------------------------------------------------------------ topics

# (topic, weight, pattern). Patterns are case-insensitive unless they begin with "(?-i)". Rule numbers and the
# standard's own phrases weigh most; the authorities each standard rests on next; shared words least.
_F = [
    # Rule 12(b)(6)
    ("r12b6", 6, r"12\s?\(b\)\s?\(6\)"), ("r12b6", 3, r"fail(?:ure|s|ed)?\s+to\s+state\s+a\s+claim"),
    ("r12b6", 3, r"pleading\s+standard"),
    ("r12b6", 4, r"plausible\s+on\s+its\s+face"), ("r12b6", 3, r"facial(?:ly)?\s+plausib"), ("r12b6", 3, r"(?-i:Twombly)"),
    ("r12b6", 3, r"(?-i:Iqbal)"), ("r12b6", 3, r"labels\s+and\s+conclusions"), ("r12b6", 3, r"formulaic\s+recitation"),
    ("r12b6", 3, r"speculative\s+level"), ("r12b6", 2, r"well[- ]?plead(?:ed)?\s+(?:factual\s+allegations|facts)"),
    ("r12b6", 3, r"(?-i:Lormand)"), ("r12b6", 2, r"(?-i:Gonzalez v\. Kay)"), ("r12b6", 2, r"(?-i:Collins v\. Morgan Stanley)"),
    ("r12b6", 2, r"(?-i:Katrina Canal Breaches)"), ("r12b6", 2, r"(?-i:Great Lakes Dredge)"), ("r12b6", 2, r"(?-i:Bosarge)"),
    ("r12b6", 2, r"(?-i:Inclusive Communities)"), ("r12b6", 2, r"(?-i:Gines v\.)"), ("r12b6", 2, r"(?-i:Lone Star Fund)"),
    ("r12b6", 2, r"(?-i:Plotkin)"), ("r12b6", 2, r"(?-i:Gentilello)"), ("r12b6", 2, r"(?-i:Cuvillier)"),
    ("r12b6", 2, r"viewed\s+with\s+disfavor"), ("r12b6", 2, r"(?-i:Beavers v\.)"), ("r12b6", 2, r"(?-i:Arias-Benn)"),
    ("r12b6", 2, r"(?-i:Kennedy v\. Chase Manhattan)"), ("r12b6", 2, r"(?-i:Ferrer v\. Chevron)"), ("r12b6", 2, r"(?-i:Brand Coupon)"),
    ("r12b6", 2, r"(?-i:Funk v\. Stryker)"), ("r12b6", 2, r"(?-i:Scanlan v\.)"), ("r12b6", 2, r"(?-i:Heinze v\. Tesco)"),
    ("r12b6", 2, r"unadorned,?\s+the[- ]?defendant[- ]?unlawfully"), ("r12b6", 2, r"threadbare\s+recitals"),
    ("r12b6", 2, r"naked\s+assertion"), ("r12b6", 2, r"sheer\s+possibility"), ("r12b6", 2, r"legal\s+conclusions\s+masquerading"),
    ("r12b6", 2, r"accept(?:s|ed)?\s+(?:as\s+true\s+)?all\s+well[- ]?pleaded"), ("r12b6", 1, r"light\s+most\s+favorable\s+to\s+the\s+plaintiff"),
    ("r12b6", 1, r"motions?\s+to\s+dismiss"), ("r12b6", 1, r"rule\s+8\s?\(a\)"), ("r12b6", 1, r"short\s+and\s+plain\s+statement"),
    ("r12b6", 2, r"reasonable\s+inference\s+that\s+the\s+defendant\s+is\s+liable"), ("r12b6", 1, r"(?-i:Leatherman)"),
    ("r12b6", 1, r"(?-i:Tellabs)"), ("r12b6", 1, r"(?-i:Haines v\. Kerner)"), ("r12b6", 1, r"(?-i:Hale v\. King)"),
    ("r12b6", 1, r"(?-i:Erickson v\. Pardus)"), ("r12b6", 1, r"(?-i:Carbe v\.)"), ("r12b6", 1, r"(?-i:Allen v\. Hays)"),
    ("r12b6", 2, r"(?-i:Wampler)"), ("r12b6", 2, r"(?-i:Walker v\. Beaumont)"), ("r12b6", 1, r"(?-i:Jones v\. Greninger)"),
    ("r12b6", 2, r"(?-i:Hodge v\. Engleman)"), ("r12b6", 2, r"(?-i:Spivey v\.)"), ("r12b6", 2, r"(?-i:Taylor v\. Books A Million)"),
    # Rule 12(b)(1)
    ("r12b1", 6, r"12\s?\(b\)\s?\(1\)"), ("r12b1", 4, r"subject[- ]?matter\s+jurisdiction"), ("r12b1", 1, r"lack\s+of\s+jurisdiction"),
    ("r12b1", 4, r"(?-i:Ramming)"), ("r12b1", 3, r"(?-i:Home Builders Ass)"), ("r12b1", 3, r"(?-i:Paterson v\. Weinberger)"),
    ("r12b1", 3, r"(?-i:Williamson v\. Tucker)"), ("r12b1", 3, r"party\s+(?:asserting|invoking|seeking\s+to\s+invoke)\s+(?:federal\s+)?jurisdiction\s+bears"),
    ("r12b1", 3, r"statutory\s+or\s+constitutional\s+power\s+to\s+adjudicate"), ("r12b1", 3, r"the\s+complaint\s+alone"),
    ("r12b1", 3, r"undisputed\s+facts\s+evidenced\s+in\s+the\s+record"), ("r12b1", 2, r"courts?\s+of\s+limited\s+jurisdiction"),
    ("r12b1", 2, r"(?-i:Kokkonen)"), ("r12b1", 2, r"(?-i:Montez v\.)"), ("r12b1", 2, r"(?-i:FEMA Trailer)"),
    ("r12b1", 2, r"fac(?:ial|tual)\s+attack"), ("r12b1", 2, r"(?-i:Lujan v\. Def)"), ("r12b1", 2, r"injury\s+in\s+fact"),
    ("r12b1", 3, r"\bripe(?:ness)?\b"), ("r12b1", 2, r"justiciab"), ("r12b1", 2, r"actual\s+controvers|cases?\s+or\s+controvers(?:y|ies)|cases\s+and\s+controversies"),
    ("r12b1", 2, r"\b1331\b"), ("r12b1", 2, r"arising\s+under\s+the\s+constitution,?\s+laws,?\s+or\s+treaties"),

    ("r12b1", 1, r"\bstanding\b"), ("r12b1", 2, r"article\s+iii"), ("r12b1", 1, r"sovereign\s+immunity"), ("r12b1", 2, r"(?-i:Den Norske)"),
    ("r12b1", 2, r"(?-i:Superior MRI)"), ("r12b1", 1, r"(?-i:Spokeo)"), ("r12b1", 1, r"(?-i:Clapper v\.)"), ("r12b1", 2, r"(?-i:Menchaca)"),
    ("r12b1", 2, r"(?-i:Krim v\.)"), ("r12b1", 1, r"(?-i:Stockman v\.)"), ("r12b1", 2, r"(?-i:Barrera-Montenegro)"),
    ("r12b1", 2, r"before\s+addressing\s+any\s+attack\s+on\s+the\s+merits"), ("r12b1", 2, r"(?-i:Moran v\. Kingdom)"),
    ("r12b1", 1, r"(?-i:Irwin v\. Veterans)"), ("r12b1", 1, r"rooker[- ]feldman"), ("r12b1", 2, r"(?-i:In re Exxon Mobil)"),
    # Rule 12(b)(2)
    ("r12b2", 6, r"12\s?\(b\)\s?\(2\)"), ("r12b2", 4, r"personal\s+jurisdiction"), ("r12b2", 3, r"long[- ]?arm"),
    ("r12b2", 3, r"minimum\s+contacts"), ("r12b2", 3, r"(?-i:International Shoe)"), ("r12b2", 3, r"fair\s+play\s+and\s+substantial\s+justice"),
    ("r12b2", 2, r"general\s+(?:personal\s+)?jurisdiction"), ("r12b2", 2, r"specific\s+(?:personal\s+)?jurisdiction"),
    ("r12b2", 3, r"purposeful(?:ly)?\s+avail"), ("r12b2", 2, r"(?-i:Daimler)"), ("r12b2", 2, r"(?-i:Goodyear Dunlop)"),
    ("r12b2", 2, r"(?-i:Burger King)"), ("r12b2", 2, r"(?-i:Walden v\. Fiore)"), ("r12b2", 2, r"(?-i:Bristol-Myers)"),
    ("r12b2", 2, r"(?-i:Johnston v\. Multidata)"), ("r12b2", 2, r"(?-i:Monkton)"), ("r12b2", 2, r"(?-i:Revell v\.)"),
    ("r12b2", 2, r"(?-i:Seiferth)"), ("r12b2", 2, r"(?-i:Wilson v\. Belin)"), ("r12b2", 2, r"(?-i:Alpine View)"),
    ("r12b2", 2, r"(?-i:Ruston Gas)"), ("r12b2", 3, r"prima\s+facie\s+(?:case|showing)\s+(?:of|supporting|for)\s+(?:personal\s+)?jurisdiction"),
    ("r12b2", 2, r"(?-i:Luv N)"), ("r12b2", 2, r"(?-i:Freudensprung)"), ("r12b2", 2, r"(?-i:Sangha)"), ("r12b2", 2, r"(?-i:McFadin)"),
    ("r12b2", 2, r"(?-i:Latshaw)"), ("r12b2", 2, r"(?-i:Stroman Realty)"), ("r12b2", 2, r"(?-i:Clemens v\. McNamee)"),
    ("r12b2", 2, r"(?-i:Nuovo Pignone)"), ("r12b2", 2, r"13:3201"), ("r12b2", 2, r"(?-i:Ford Motor Co\. v\. Mont)"),
    # Rule 12(b)(3)
    ("r12b3", 6, r"12\s?\(b\)\s?\(3\)"), ("r12b3", 4, r"improper\s+venue"), ("r12b3", 4, r"1406\s?\(a\)"), ("r12b3", 2, r"\b1406\b"),
    ("r12b3", 3, r"\b1391\b"), ("r12b3", 2, r"venue\s+is\s+(?:im)?proper"), ("r12b3", 2, r"(?-i:Braspetro)"), ("r12b3", 2, r"wrong\s+(?:venue|division)"),
    ("r12b3", 2, r"(?-i:Ambraco)"), ("r12b3", 1, r"(?-i:Atlantic Marine)"), ("r12b3", 4, r"(?-i:Polizzi v\. Cowles)"),
    ("r12b3", 5, r"venue\s+(?:is\s+)?governed\s+by\s+(?:28\s+U\.S\.C\.\s+)?§+\s?1441|removed\s+(?:actions?|cases?),?\s+(?:the\s+)?(?:proper\s+)?venue|"
                 r"venue\s+(?:of|for|in)\s+(?:a\s+|an\s+)?removed\s+(?:actions?|cases?)"),   # venue of a removed action (§ 1441(a), not § 1391)
    # Rule 12(b)(4)-(5)
    ("r12b5", 6, r"12\s?\(b\)\s?\([45]\)"), ("r12b5", 4, r"insufficien(?:t|cy\s+of)\s+(?:service\s+of\s+)?process"),
    ("r12b5", 3, r"service\s+of\s+process"), ("r12b5", 3, r"\b4\s?\(m\)"), ("r12b5", 3, r"90\s+days\s+after\s+the\s+complaint\s+is\s+filed"),
    ("r12b5", 2, r"(?-i:Carimi)"), ("r12b5", 3, r"(?-i:Sys(?:tems|\.) Signs)"), ("r12b5", 2, r"(?-i:Aetna Bus)"),
    ("r12b5", 3, r"(?-i:Thrasher)"), ("r12b5", 2, r"(?-i:Millan v\.)"), ("r12b5", 2, r"(?-i:Lindsey v\. U\.S\. R\.R\.)"),
    ("r12b5", 2, r"(?-i:Gartin)"), ("r12b5", 3, r"serving\s+party\s+bears\s+the\s+burden"), ("r12b5", 1, r"\bserv(?:ice|ed)\b"),
    ("r12b5", 3, r"(?<![\d(])4\s?\([ehj]\)"), ("r12b5", 2, r"domiciliary\s+service"), ("r12b5", 1, r"personal\s+service"),
    ("r12b5", 2, r"\bsummons\b"), ("r12b5", 2, r"(?:La\.\s?Code\s?Civ\.\s?Proc\.|C\.C\.P\.)\s?arts?\.\s?12(?:3[1-9]|6[1-6])\b"),
    ("r12b5", 2, r"proper(?:ly)?\s+serv"),
    # Rule 12(c)
    ("r12c", 7, r"12\s?\(c\)"), ("r12c", 6, r"judgment\s+on\s+the\s+pleadings"), ("r12c", 3, r"pleadings\s+are\s+closed"),
    ("r12c", 2, r"(?-i:Great Plains Tr)"), ("r12c", 2, r"(?-i:Hebert Abstract)"), ("r12c", 2, r"(?-i:Brittan Commc)"),
    ("r12c", 2, r"(?-i:Doe v\. MySpace)"), ("r12c", 2, r"(?-i:Hughes v\. Tobacco)"), ("r12c", 2, r"(?-i:Ackerson v\. Bean)"),
    ("r12c", 2, r"(?-i:Jebaco)"), ("r12c", 1, r"(?-i:Waller v\. Hanlon)"),
    # Rule 12(e)
    ("r12e", 7, r"12\s?\(e\)"), ("r12e", 6, r"more\s+definite\s+statement"), ("r12e", 4, r"so\s+vague\s+or\s+ambiguous"),
    ("r12e", 2, r"(?-i:Babcock & Wilcox)"), ("r12e", 3, r"(?-i:Mitchell v\. E-Z Way)"), ("r12e", 1, r"(?-i:Swierkiewicz)"),
    # Rule 12(f)
    ("r12f", 7, r"12\s?\(f\)"), ("r12f", 6, r"redundant,?\s+immaterial,?\s+impertinent,?\s+or\s+scandalous"), ("r12f", 2, r"motions?\s+to\s+strike"),
    ("r12f", 3, r"strike\s+from\s+a\s+pleading"), ("r12f", 1, r"drastic\s+remedy"), ("r12f", 3, r"(?-i:Augustus v\.)"),
    ("r12f", 3, r"(?-i:Niblo)"), ("r12f", 2, r"(?-i:Bertucci)"), ("r12f", 2, r"(?-i:Woodfield v\.)"), ("r12f", 2, r"insufficient\s+defense"),
    # Rule 9(b)
    ("r9b", 7, r"(?<![\d(])9\s?\(b\)"), ("r9b", 3, r"particularity"), ("r9b", 4, r"who,?\s+what,?\s+when,?\s+where,?\s+and\s+how"),
    ("r9b", 4, r"circumstances\s+constituting\s+fraud"), ("r9b", 3, r"(?-i:Benchmark Elec)"), ("r9b", 2, r"(?-i:Dorsey v\. Portfolio)"),
    ("r9b", 3, r"(?-i:Williams v\. WMX)"), ("r9b", 2, r"(?-i:Tuchman)"), ("r9b", 2, r"(?-i:Grubbs)"), ("r9b", 3, r"time,?\s+place,?\s+and\s+contents"),
    ("r9b", 2, r"(?-i:Herrmann Holdings)"), ("r9b", 2, r"(?-i:Flaherty)"), ("r9b", 2, r"fraud\s+or\s+mistake"), ("r9b", 2, r"(?-i:Shushany)"),
    # Rule 56
    ("r56", 3, r"summary\s+judgment"), ("r56", 5, r"rule\s+56"), ("r56", 5, r"\b56\s?\([acde]\)"),
    ("r56", 5, r"genuine\s+(?:dispute|issue)s?\s+(?:as\s+to|of)\s+(?:any\s+)?material\s+facts?"), ("r56", 4, r"no\s+genuine\s+(?:dispute|issue)"),
    ("r56", 4, r"(?-i:Celotex)"), ("r56", 4, r"(?-i:Liberty Lobby)"), ("r56", 3, r"(?-i:Matsushita)"), ("r56", 4, r"(?-i:Little v\. Liquid Air)"),
    ("r56", 3, r"(?-i:Delta & Pine)"), ("r56", 3, r"metaphysical\s+doubt"), ("r56", 2, r"scintilla"), ("r56", 2, r"non-?moving\s+party"),
    ("r56", 2, r"\bnon-?movant"), ("r56", 3, r"reasonable\s+jury\s+could\s+return\s+a\s+verdict"), ("r56", 2, r"credibility\s+determinations"),
    ("r56", 2, r"unsubstantiated\s+assertions"), ("r56", 2, r"(?-i:Lujan v\. Nat)"), ("r56", 2, r"(?-i:Galindo)"),
    ("r56", 2, r"(?-i:Hamilton v\. Segue)"), ("r56", 2, r"(?-i:Eason v\. Thaler)"), ("r56", 2, r"(?-i:Engstrom)"),
    ("r56", 2, r"(?-i:Tolan v\. Cotton)"), ("r56", 2, r"(?-i:Int[’']l Shortstop)"), ("r56", 3, r"(?-i:Ragas)"), ("r56", 2, r"(?-i:Forsyth v\. Barr)"),
    ("r56", 2, r"(?-i:Simbaki)"), ("r56", 2, r"(?-i:Duffie)"), ("r56", 3, r"beyond\s+peradventure"), ("r56", 2, r"(?-i:Fontenot v\. Upjohn)"),
    ("r56", 2, r"(?-i:Boudreaux v\. Swift)"), ("r56", 2, r"(?-i:Cutting Underwater)"), ("r56", 2, r"(?-i:Stults)"), ("r56", 2, r"(?-i:Malacara)"),
    ("r56", 2, r"(?-i:Royal v\. CCC)"), ("r56", 2, r"burden\s+of\s+proof\s+at\s+trial"), ("r56", 3, r"partial\s+summary\s+judgment"),
    ("r56", 2, r"(?-i:Coleman v\. Hous)"), ("r56", 2, r"(?-i:Wallace v\. Tex\. Tech)"), ("r56", 1, r"(?-i:Reeves v\. Sanderson)"),
    ("r56", 2, r"(?-i:Sanders v\. Christwood)"), ("r56", 1, r"\bmovant\b"),
    # Removal and remand
    ("remand", 4, r"\b1447\b"), ("remand", 3, r"\b1441\b"), ("remand", 3, r"\b1446\b"), ("remand", 3, r"\bremand"), ("remand", 2, r"\bremov(?:al|ed|e)\b"),
    ("remand", 3, r"federal\s+officer\s+removal"), ("remand", 3, r"\b1442\b"), ("remand", 2, r"removal\s+statute"),
    ("remand", 2, r"party\s+seeking\s+(?:the\s+)?federal\s+forum"),
    ("remand", 3, r"removing\s+(?:party|defendants?)"), ("remand", 5, r"removal\s+statutes?\s+(?:are|is|should\s+be|must\s+be)\s+(?:to\s+be\s+)?strictly\s+construed"),
    ("remand", 2, r"strictly\s+construed"), ("remand", 4, r"(?-i:Manguno)"), ("remand", 4, r"(?-i:Gasch)"), ("remand", 3, r"(?-i:Gutierrez v\. Flores)"),
    ("remand", 3, r"(?-i:R ?& ?H Oil)"), ("remand", 3, r"(?-i:De Aguilar)"), ("remand", 2, r"(?-i:Acuna)"), ("remand", 3, r"amount\s+in\s+controversy"),
    ("remand", 3, r"facially\s+apparent"), ("remand", 2, r"(?-i:Grupo Dataflux)"), ("remand", 4, r"doubts\s+regarding\s+whether\s+removal"),
    ("remand", 3, r"resolved\s+(?:against\s+federal\s+jurisdiction|in\s+favor\s+of\s+remand)"), ("remand", 3, r"(?-i:Shamrock Oil)"),
    ("remand", 2, r"(?-i:Vaillancourt)"), ("remand", 2, r"(?-i:Settlement Funding)"), ("remand", 2, r"(?-i:Vantage Drilling)"),
    ("remand", 2, r"well-?pleaded\s+complaint\s+rule"), ("remand", 3, r"forum[- ]defendant"), ("remand", 2, r"complete(?:ly)?\s+divers(?:ity|e)"),
    ("remand", 2, r"\b1332\b"), ("remand", 2, r"(?-i:Garcia v\. Koch)"), ("remand", 2, r"(?-i:Luckett)"), ("remand", 2, r"(?-i:St\. Paul Mercury)"),
    ("remand", 2, r"(?-i:Simon v\. Wal-Mart)"), ("remand", 2, r"(?-i:Carpenter v\. Wichita)"), ("remand", 2, r"(?-i:Martin v\. Franklin Capital)"),
    ("remand", 2, r"(?-i:Valdes v\. Wal-Mart)"), ("remand", 1, r"(?-i:Caterpillar)"), ("remand", 2, r"(?-i:Howery)"), ("remand", 1, r"(?-i:Mumfrey)"),
    # Improper joinder
    ("joinder", 6, r"(?:improper|fraudulent)\s+joinder"), ("joinder", 5, r"(?:improperly|fraudulently)\s+joined"), ("joinder", 5, r"(?-i:Smallwood)"),
    ("joinder", 5, r"no\s+reasonable\s+basis\s+for\s+the\s+district\s+court\s+to\s+predict"), ("joinder", 3, r"(?-i:Travis v\. Irby)"),
    ("joinder", 3, r"(?-i:Mumfrey)"), ("joinder", 3, r"(?-i:Int[’']l Energy Ventures)"), ("joinder", 2, r"(?-i:Cuevas v\.)"),
    ("joinder", 2, r"(?-i:Guillory v\. PPG)"), ("joinder", 2, r"(?-i:Hornbuckle)"), ("joinder", 3, r"piercing\s+the\s+pleadings"),
    ("joinder", 3, r"summary\s+inquiry"), ("joinder", 4, r"actual\s+fraud\s+in\s+the\s+pleading\s+of\s+jurisdictional\s+facts"),
    ("joinder", 3, r"(?-i:Flagg v\. Stryker)"), ("joinder", 2, r"non-?diverse\s+defendant"), ("joinder", 2, r"in-state\s+defendant"),
    ("joinder", 2, r"(?-i:Davidson v\. Ga)"), ("joinder", 2, r"(?-i:Ross v\. Citifinancial)"), ("joinder", 2, r"(?-i:Griggs v\. State Farm)"),
    # Arbitration
    ("arbitration", 2, r"arbitra(?:tion|te|ble|bility|l)"), ("arbitration", 5, r"federal\s+arbitration\s+act"), ("arbitration", 3, r"(?-i:\bFAA\b)"),
    ("arbitration", 4, r"\b9\s+U\.\s?S\.\s?C\.\s+§+\s?[1-4]\b"), ("arbitration", 5, r"valid\s+agreement\s+to\s+arbitrate"),
    ("arbitration", 3, r"agreement\s+to\s+arbitrate"), ("arbitration", 2, r"two[- ]step"), ("arbitration", 4, r"(?-i:Kubala)"),
    ("arbitration", 3, r"delegation\s+(?:clause|provision)"), ("arbitration", 3, r"(?-i:Henry Schein)"), ("arbitration", 3, r"(?-i:Rent-A-Center)"),
    ("arbitration", 2, r"(?-i:Moses H\. Cone)"), ("arbitration", 3, r"(?-i:Edwards v\. Doordash)"), ("arbitration", 3, r"(?-i:Will-Drill)"),
    ("arbitration", 3, r"(?-i:Webb v\. Investacorp)"), ("arbitration", 2, r"(?-i:Sherer v\.)"), ("arbitration", 4, r"presumption\s+(?:in\s+favor\s+of|of)\s+arbitra"),
    ("arbitration", 2, r"(?-i:AT&T Mobility)"), ("arbitration", 2, r"(?-i:First Options)"), ("arbitration", 2, r"(?-i:Volt Info)"),
    ("arbitration", 2, r"(?-i:Banc One)"), ("arbitration", 2, r"(?-i:Polyflow)"), ("arbitration", 2, r"(?-i:Arnold v\. Homeaway)"),
    ("arbitration", 5, r"compel\s+arbitration"), ("arbitration", 2, r"(?-i:Klein v\. Nabors)"), ("arbitration", 2, r"(?-i:Grigson)"),
    ("arbitration", 2, r"(?-i:Bridas)"), ("arbitration", 2, r"(?-i:Jones v\. Halliburton)"),
    # Rule 702
    ("daubert", 6, r"rule\s+702"), ("daubert", 6, r"evid(?:ence|\.)\s+702"),
    ("daubert", 3, r"(?:rule|evid(?:ence|\.))\s+701"), ("daubert", 2, r"lay\s+(?:opinion|witness)"), ("daubert", 2, r"\b702\b"), ("daubert", 5, r"(?-i:Daubert)"),
    ("daubert", 4, r"(?-i:Kumho)"), ("daubert", 4, r"gatekeep"), ("daubert", 2, r"expert\s+testimony"), ("daubert", 1, r"expert\s+(?:witness|opinion)"),
    ("daubert", 1, r"reliab"), ("daubert", 3, r"(?-i:Moore v\. Ashland)"), ("daubert", 3, r"(?-i:Pipitone)"), ("daubert", 2, r"(?-i:Guy v\. Crown)"),
    ("daubert", 3, r"(?-i:Joiner)"), ("daubert", 2, r"(?-i:Paz v\. Brush)"), ("daubert", 2, r"(?-i:Puga v\.)"), ("daubert", 3, r"(?-i:Primrose)"),
    ("daubert", 2, r"(?-i:Viterbo)"), ("daubert", 2, r"(?-i:Hodges v\. Mack)"), ("daubert", 1, r"(?-i:Mathis v\. Exxon)"), ("daubert", 2, r"(?-i:Seaman v\. Seacor)"),
    ("daubert", 2, r"(?-i:Burleson)"), ("daubert", 2, r"(?-i:Wells v\. SmithKline)"), ("daubert", 3, r"vigorous\s+cross-?examination"),
    ("daubert", 3, r"presentation\s+of\s+contrary\s+evidence"), ("daubert", 2, r"(?-i:Carlson v\. Bioremedi)"), ("daubert", 2, r"(?-i:Johnson v\. Arkema)"),
    ("daubert", 2, r"(?-i:Watkins v\. Telsmith)"), ("daubert", 2, r"(?-i:Curtis v\. M)"), ("daubert", 2, r"(?-i:Bocanegra)"),
    ("daubert", 2, r"(?-i:Knight v\. Kirby)"), ("daubert", 3, r"14\.38\s+Acres"), ("daubert", 2, r"(?-i:Huss v\. Gayden)"),
    # Motions in limine
    ("limine", 6, r"in\s+limine"), ("limine", 3, r"(?-i:Luce v\.)"), ("limine", 3, r"rule\s+40[123]\b"), ("limine", 4, r"evid(?:ence|\.)\s+40[123]\b"),
    ("limine", 3, r"unfair\s+prejudice"), ("limine", 2, r"relevant\s+evidence"), ("limine", 4, r"clearly\s+inadmissible\s+on\s+all\s+potential\s+grounds"),
    ("limine", 3, r"(?-i:Hawthorne Partners)"), ("limine", 2, r"evidentiary\s+rulings"), ("limine", 2, r"deferred\s+until\s+trial"),
    ("limine", 2, r"(?-i:Rivera v\. Salazar)"), ("limine", 2, r"(?-i:Mi-Jack)"), ("limine", 2, r"inadmissible\s+evidence"), ("limine", 1, r"admissib"),
    ("limine", 2, r"rule\s+404"),
    # Preliminary injunction and TRO
    ("injunction", 6, r"preliminary\s+injunct"), ("injunction", 6, r"temporary\s+restraining\s+order"), ("injunction", 3, r"(?-i:\bTRO\b)"),
    ("injunction", 2, r"\binjunctions?\b"), ("injunction", 3, r"pre-?filing\s+injunctions?"), ("injunction", 3, r"all\s+writs\s+act"),
    ("injunction", 4, r"rule\s+65"), ("injunction", 5, r"substantial\s+likelihood\s+(?:of\s+success|that\s+\w+\s+will\s+prevail)"),
    ("injunction", 3, r"irreparable\s+(?:harm|injury)"), ("injunction", 3, r"balance\s+of\s+(?:the\s+)?(?:equities|hardships)"),
    ("injunction", 4, r"threatened\s+injury\s+(?:to\s+the\s+movant\s+)?outweighs"), ("injunction", 4, r"will\s+not\s+disserve\s+the\s+public\s+interest"),
    ("injunction", 1, r"public\s+interest"), ("injunction", 4, r"(?-i:Winter v\. Nat)"), ("injunction", 2, r"extraordinary\s+(?:and\s+drastic\s+)?remedy"),
    ("injunction", 4, r"clearly\s+carried\s+the\s+burden\s+of\s+persuasion"), ("injunction", 3, r"(?-i:Canal Auth)"),
    ("injunction", 3, r"(?-i:Miss(?:issippi|\.) Power & Light)"), ("injunction", 3, r"(?-i:Janvey v\. Alguire)"), ("injunction", 3, r"(?-i:Bluefield Water)"),
    ("injunction", 2, r"(?-i:Valley v\. Rapides)"), ("injunction", 2, r"(?-i:Allied Mktg)"), ("injunction", 2, r"(?-i:Karaha Bodas)"),
    ("injunction", 2, r"(?-i:Jackson Women)"), ("injunction", 2, r"(?-i:Byrum v\.)"), ("injunction", 2, r"(?-i:Lake Charles Diesel)"),
    ("injunction", 2, r"(?-i:PCI Transp)"), ("injunction", 2, r"(?-i:Daniels Health)"), ("injunction", 3, r"(?-i:Mazurek)"), ("injunction", 2, r"status\s+quo"),
    ("injunction", 2, r"(?-i:Texans for Free)"), ("injunction", 2, r"(?-i:Speaks v\. Kruse)"), ("injunction", 2, r"(?-i:Opulent Life)"),
    # Reconsideration
    ("recon", 6, r"59\s?\(e\)"), ("recon", 3, r"54\s?\(b\)"), ("recon", 3, r"reconsider"), ("recon", 4, r"motions?\s+(?:for|to)\s+reconsider"),
    ("recon", 5, r"(?-i:Templet)"), ("recon", 4, r"manifest\s+errors?\s+of\s+law\s+or\s+fact"), ("recon", 2, r"newly\s+discovered\s+evidence"),
    ("recon", 4, r"intervening\s+change\s+in\s+(?:the\s+)?controlling\s+law"), ("recon", 4, r"used\s+sparingly"), ("recon", 4, r"(?-i:Austin v\. Kroger)"),
    ("recon", 2, r"(?-i:Schiller v\. Physicians)"), ("recon", 3, r"rehash"), ("recon", 3, r"(?-i:Lavespere)"), ("recon", 2, r"(?-i:Castrillo)"),
    ("recon", 2, r"(?-i:Waltman)"), ("recon", 4, r"alter\s+or\s+amend\s+(?:a|the)\s+judgment"), ("recon", 2, r"(?-i:Contango)"),
    ("recon", 2, r"(?-i:Fields v\. Pool)"), ("recon", 2, r"(?-i:Rosenblatt)"), ("recon", 2, r"(?-i:Benjamin Moore)"), ("recon", 2, r"(?-i:Clancy v\.)"),
    ("recon", 2, r"as\s+justice\s+requires"), ("recon", 3, r"revise[sd]?\s+at\s+any\s+time"), ("recon", 2, r"interlocutory\s+order"),
    ("recon", 2, r"(?-i:Gulf Fleet)"), ("recon", 2, r"(?-i:Livingston Downs)"), ("recon", 2, r"(?-i:Simon v\. United States)"),
    # Rule 60(b)
    ("r60b", 7, r"60\s?\(b\)"), ("r60b", 3, r"relief\s+from\s+(?:a\s+|the\s+|an\s+)?(?:final\s+)?(?:judgment|order)"), ("r60b", 3, r"rule\s+60\b"),
    ("r60b", 5, r"mistake,?\s+inadvertence,?\s+surprise,?\s+or\s+excusable\s+neglect"), ("r60b", 2, r"excusable\s+neglect"),
    ("r60b", 4, r"any\s+other\s+reason\s+that\s+justifies\s+relief"), ("r60b", 3, r"(?-i:Hesling)"), ("r60b", 3, r"(?-i:Seven Elves)"),
    ("r60b", 2, r"(?-i:Gonzalez v\. Crosby)"), ("r60b", 3, r"(?-i:Bohlin)"), ("r60b", 2, r"(?-i:Rocha v\. Thaler)"), ("r60b", 2, r"extraordinary\s+circumstances"),
    ("r60b", 2, r"(?-i:Lyles v\. Medtronic)"), ("r60b", 2, r"(?-i:Carter v\. Fenner)"), ("r60b", 2, r"(?-i:Pioneer Inv)"), ("r60b", 2, r"(?-i:Ackermann)"),
    ("r60b", 2, r"(?-i:Batts v\.)"), ("r60b", 2, r"(?-i:Fackelman)"), ("r60b", 2, r"void\s+judgment"),
    ("r60b", 4, r"60\s?\(d\)"), ("r60b", 2, r"fraud\s+(?:on|upon)\s+the\s+court"),
    # Leave to amend
    ("amend", 7, r"15\s?\(a\)"), ("amend", 5, r"freely\s+give\s+leave\s+when\s+justice\s+so\s+requires"), ("amend", 3, r"leave\s+to\s+amend"),
    ("amend", 4, r"freely\s+give[n]?\s+leave"), ("amend", 4, r"(?-i:Foman)"), ("amend", 4, r"undue\s+delay,?\s+bad\s+faith,?\s+or\s+dilatory\s+motive"),
    ("amend", 2, r"futil"), ("amend", 10, r"(?:amendment|amend)\s+(?:is|would\s+be|will\s+be|may\s+be)\s+futile|futil\w*\s+of\s+(?:the\s+)?"
                                          r"(?:proposed\s+)?amendment|proposed\s+amendment"), ("amend", 5, r"16\s?\(b\)\s?\(4\)"), ("amend", 3, r"16\s?\(b\)"), ("amend", 2, r"scheduling\s+order"),
    ("amend", 3, r"(?-i:S ?& ?W Enters)"), ("amend", 2, r"(?-i:Squyres)"), ("amend", 3, r"(?-i:Marucci)"), ("amend", 2, r"(?-i:Jones v\. Robinson)"),
    ("amend", 2, r"(?-i:Smith v\. EMC)"), ("amend", 2, r"(?-i:Lyn-Lea)"), ("amend", 2, r"(?-i:Rosenzweig)"), ("amend", 3, r"(?-i:Stripling)"),
    ("amend", 2, r"(?-i:Jacobsen v\. Osborne)"), ("amend", 2, r"(?-i:Mayeaux)"), ("amend", 2, r"(?-i:Wimm v\.)"), ("amend", 3, r"(?-i:Dussouy)"),
    ("amend", 2, r"(?-i:Martin[’']s Herend)"), ("amend", 2, r"(?-i:Fahim)"), ("amend", 2, r"(?-i:Reliance Ins\. Co\. v\. La\. Land)"),
    ("amend", 2, r"(?-i:Filgueira)"), ("amend", 3, r"rule\s+15\b"), ("amend", 2, r"(?-i:Thomas v\. Chevron)"),
    # Transfer of venue
    ("transfer", 7, r"1404\s?\(a\)"), ("transfer", 3, r"\b1404\b"), ("transfer", 4, r"convenience\s+of\s+(?:the\s+)?parties\s+and\s+witnesses"),
    ("transfer", 4, r"(?-i:In re Volkswagen)"), ("transfer", 3, r"private[- ]interest\s+factors"), ("transfer", 2, r"public[- ]interest\s+factors"),
    ("transfer", 4, r"clearly\s+more\s+convenient"), ("transfer", 2, r"(?-i:Atlantic Marine)"), ("transfer", 2, r"(?-i:In re Clarke)"),
    ("transfer", 2, r"(?-i:In re TikTok)"), ("transfer", 2, r"(?-i:Defense Distributed)"), ("transfer", 3, r"transfer\s+(?:of\s+)?venue"),
    ("transfer", 4, r"motions?\s+to\s+transfer"), ("transfer", 2, r"transferee\s+(?:court|forum|venue|district)"), ("transfer", 2, r"(?-i:In re Radmax)"),
    ("transfer", 2, r"(?-i:Horseshoe Ent)"), ("transfer", 2, r"(?-i:Peteet)"), ("transfer", 2, r"(?-i:Van Dusen)"),
    ("transfer", 3, r"relative\s+ease\s+of\s+access\s+to\s+sources\s+of\s+proof"), ("transfer", 3, r"availability\s+of\s+compulsory\s+process"),
    ("transfer", 3, r"localized\s+interests\s+decided\s+at\s+home"), ("transfer", 2, r"forum[- ]selection\s+clauses?"),
    # Forum non conveniens
    ("fnc", 7, r"forum\s+non\s+conveniens"), ("fnc", 4, r"(?-i:Piper Aircraft)"), ("fnc", 3, r"(?-i:Gulf Oil Corp\. v\. Gilbert)"),
    ("fnc", 4, r"available\s+and\s+adequate\s+(?:alternative\s+)?forum"), ("fnc", 4, r"adequate\s+alternative\s+forum"), ("fnc", 2, r"alternative\s+forum"),
    ("fnc", 3, r"(?-i:DTEX)"), ("fnc", 2, r"(?-i:Saqui)"), ("fnc", 3, r"(?-i:McLennan)"), ("fnc", 3, r"(?-i:Vasquez v\. Bridgestone)"),
    ("fnc", 3, r"(?-i:Barnett v\. DynCorp)"), ("fnc", 3, r"(?-i:Sinochem)"), ("fnc", 2, r"(?-i:Kempe)"), ("fnc", 3, r"(?-i:Weber v\. PACT)"),
    ("fnc", 2, r"(?-i:Dickson Marine)"), ("fnc", 1, r"foreign\s+forum"),
    # Stay
    ("stay", 4, r"motions?\s+to\s+stay"), ("stay", 4, r"stay\s+(?:of\s+)?(?:the\s+|all\s+)?(?:proceedings|this\s+(?:case|matter|action|litigation)|discovery|litigation)"),
    ("stay", 5, r"stay\s+pending\s+appeal"), ("stay", 5, r"(?-i:Landis)"), ("stay", 5, r"power\s+to\s+stay\s+proceedings\s+is\s+incidental"),
    ("stay", 4, r"(?-i:Nken)"), ("stay", 3, r"(?-i:Wedgeworth)"), ("stay", 2, r"(?-i:Coastal \(Bermuda\))"), ("stay", 2, r"(?-i:Clinton v\. Jones)"),
    ("stay", 3, r"(?-i:Petrus v\. Bowen)"), ("stay", 2, r"(?-i:Ind\. State Police)"), ("stay", 2, r"(?-i:Ramu Corp)"), ("stay", 2, r"(?-i:McKnight v\. Blanchard)"),
    ("stay", 2, r"(?-i:Ruiz v\. Estelle)"), ("stay", 2, r"(?-i:Hilton v\. Braunskill)"), ("stay", 3, r"fair\s+possibility\s+that\s+the\s+stay"),
    ("stay", 3, r"hardship\s+or\s+inequity"), ("stay", 2, r"conserve\s+judicial\s+resources"), ("stay", 1, r"\bstay(?:ed|ing|s)?\b"),
    ("stay", 2, r"(?-i:Greco v\.)"), ("stay", 2, r"(?-i:Arnold v\. Garlock)"),
    # Default judgment
    ("default", 7, r"default\s+judgment"), ("default", 6, r"rule\s+55"), ("default", 5, r"\b55\s?\([ab]\)"), ("default", 4, r"entry\s+of\s+default"),
    ("default", 3, r"(?-i:Lewis v\. Lynn)"), ("default", 4, r"(?-i:Nishimatsu)"), ("default", 3, r"(?-i:Sun Bank of Ocala)"),
    ("default", 3, r"(?-i:Wooten v\.)"), ("default", 3, r"(?-i:Lindsey v\. Prive)"), ("default", 2, r"deemed\s+(?:to\s+have\s+been\s+|to\s+be\s+)?admitted"),
    ("default", 2, r"drastic\s+remedy"), ("default", 2, r"(?-i:Ganther)"), ("default", 3, r"(?-i:(?:New York|N\.Y\.) Life Ins\. Co\. v\. Brown)"),
    ("default", 2, r"(?-i:Jenkens & Gilchrist)"), ("default", 2, r"(?-i:Fincanon)"), ("default", 2, r"(?-i:James v\. Frame)"),
    ("default", 2, r"(?-i:Rogers v\. Hartford)"), ("default", 2, r"sum\s+certain"),
    # Attorney's fees
    ("fees", 2, r"attorney['’]?s?['’]?\s+fees"), ("fees", 6, r"lodestar"), ("fees", 4, r"reasonable\s+hourly\s+rate"),
    ("fees", 4, r"hours\s+reasonably\s+expended"), ("fees", 4, r"(?-i:Johnson v\. Ga(?:\.|eorgia) Highway)"), ("fees", 4, r"(?-i:Johnson factors)"),
    ("fees", 4, r"(?-i:Hensley)"), ("fees", 3, r"(?-i:Blum v\. Stenson)"), ("fees", 3, r"(?-i:Perdue v\. Kenny)"), ("fees", 3, r"(?-i:Combs v\. City of Huntington)"),
    ("fees", 3, r"(?-i:Black v\. SettlePou)"), ("fees", 3, r"(?-i:Heidtman)"), ("fees", 3, r"(?-i:Kellstrom)"), ("fees", 3, r"(?-i:Watkins v\. Fordice)"),
    ("fees", 4, r"billing\s+judgment"), ("fees", 3, r"prevailing\s+market\s+rate"), ("fees", 3, r"(?-i:Saizan)"), ("fees", 2, r"(?-i:Alberti)"),
    ("fees", 2, r"(?-i:Migis)"), ("fees", 2, r"(?-i:Shipes)"), ("fees", 2, r"(?-i:Tollett)"), ("fees", 2, r"(?-i:Wegner)"), ("fees", 2, r"(?-i:Fox v\. Vice)"),
    ("fees", 2, r"(?-i:Walker v\. U\.S\. Dep[’']t of Hous)"), ("fees", 2, r"(?-i:Jimenez v\. Wood)"),
    ("fees", 4, r"reasonableness\s+of\s+(?:the\s+)?(?:attorney['’]?s?['’]?\s+)?fees"), ("fees", 3, r"\bfee\s+awards?\b"),
    ("fees", 3, r"award\s+(?:of|for)\s+(?:reasonable\s+)?attorney['’]?s?['’]?\s+fees"), ("fees", 3, r"(?-i:Rivet v\.)"),
    ("fees", 3, r"hours\s+worked\s+by\s+(?:an?|the)\s+(?:reasonable\s+)?hourly\s+rate"),
    # Motions to compel
    ("compel", 5, r"motions?\s+to\s+compel(?!\s+arbitration)"), ("compel", 5, r"26\s?\(b\)\s?\(1\)"), ("compel", 3, r"rule\s+37\b(?!\s?\([be]\))"), ("compel", 4, r"\b37\s?\(a\)"),
    ("compel", 5, r"proportional\s+to\s+the\s+needs\s+of\s+the\s+case"), ("compel", 4, r"relevant\s+to\s+any\s+party['’]s\s+claim\s+or\s+defense"),
    ("compel", 3, r"scope\s+of\s+discovery"), ("compel", 1, r"\bdiscovery\b"), ("compel", 2, r"rule\s+3[34]\b"), ("compel", 3, r"(?-i:Crosby v\. La\. Health)"),
    ("compel", 3, r"(?-i:McLeod, Alexander)"), ("compel", 3, r"(?-i:Merrill v\. Waffle House)"), ("compel", 4, r"party\s+resisting\s+discovery"),
    ("compel", 2, r"(?-i:Hickman v\. Taylor)"), ("compel", 2, r"(?-i:Herbert v\. Lando)"), ("compel", 3, r"rule\s+26\s?\(b\)"),
    ("compel", 3, r"unreasonably\s+cumulative\s+or\s+duplicative"), ("compel", 2, r"(?-i:Coughlin v\. Lee)"), ("compel", 1, r"(?-i:Wiwa)"),
    # Protective orders and motions to quash
    ("protective", 6, r"26\s?\(c\)"), ("protective", 5, r"protective\s+order"), ("protective", 5, r"annoyance,?\s+embarrassment,?\s+oppression,?\s+or\s+undue\s+burden"),
    ("protective", 4, r"(?-i:In re Terra)"), ("protective", 3, r"(?-i:Cazorla)"), ("protective", 2, r"(?-i:Garcia v\. Prof)"),
    ("protective", 4, r"particular\s+and\s+specific\s+demonstration\s+of\s+fact"), ("protective", 3, r"stereotyped\s+and\s+conclusory\s+statements"),
    ("protective", 2, r"(?-i:Seattle Times)"), ("protective", 4, r"motions?\s+to\s+quash"), ("protective", 3, r"\bquash"), ("protective", 4, r"rule\s+45\b"),
    ("protective", 4, r"\b45\s?\(d\)"), ("protective", 2, r"undue\s+burden"), ("protective", 2, r"(?-i:Wiwa)"), ("protective", 2, r"(?-i:Williams ex rel\. Williams)"),
    ("protective", 2, r"(?-i:MetroPCS)"), ("protective", 2, r"(?-i:Leonard v\. Martin)"), ("protective", 1, r"good\s+cause"),
    # New trial
    ("newtrial", 7, r"59\s?\(a\)"), ("newtrial", 4, r"new\s+trial"), ("newtrial", 4, r"against\s+the\s+(?:great\s+)?weight\s+of\s+the\s+evidence"),
    ("newtrial", 3, r"(?-i:Transworld Drilling)"), ("newtrial", 2, r"(?-i:Seidman)"), ("newtrial", 2, r"(?-i:Whitehead v\. Food Max)"),
    ("newtrial", 2, r"(?-i:Pryor v\. Trane)"), ("newtrial", 2, r"(?-i:Dawson v\. Wal-Mart)"), ("newtrial", 3, r"remittitur"),
    ("newtrial", 3, r"maximum\s+recovery\s+rule"), ("newtrial", 2, r"(?-i:Lucas v\. Am\. Mfg)"), ("newtrial", 3, r"(?-i:Shows v\. Jamison)"),
    ("newtrial", 2, r"(?-i:Gasperini)"), ("newtrial", 2, r"(?-i:Wellogix)"), ("newtrial", 2, r"(?-i:Carson v\. Polley)"), ("newtrial", 2, r"(?-i:Treadaway)"),
    ("newtrial", 2, r"(?-i:Scott v\. Monsanto)"), ("newtrial", 2, r"miscarriage\s+of\s+justice"), ("newtrial", 2, r"(?-i:Pagan v\. Shoney)"),
    ("newtrial", 2, r"(?-i:Conway v\. Chem)"),
    # Rule 50
    ("jmol", 6, r"rule\s+50\b"), ("jmol", 5, r"\b50\s?\([ab]\)"), ("jmol", 5, r"motions?\s+for\s+(?:a\s+)?judgment\s+as\s+a\s+matter\s+of\s+law"),
    ("jmol", 4, r"renewed\s+motion\s+for\s+judgment"), ("jmol", 5, r"legally\s+sufficient\s+evidentiary\s+basis"), ("jmol", 3, r"(?-i:Boeing Co\. v\. Shipman)"),
    ("jmol", 3, r"(?-i:Flowers v\. S\. Reg)"), ("jmol", 2, r"(?-i:Reeves v\. Sanderson)"), ("jmol", 2, r"(?-i:Ford v\. Cimarron)"),
    ("jmol", 2, r"(?-i:Foradori)"), ("jmol", 2, r"(?-i:Hiltgen)"), ("jmol", 2, r"(?-i:Cowart v\. Erwin)"), ("jmol", 2, r"(?-i:Brennan[’']s)"),
    ("jmol", 2, r"(?-i:Allstate Ins\. Co\. v\. Receivable)"),
    # Class certification
    ("classcert", 6, r"rule\s+23\b"), ("classcert", 4, r"\b23\s?\([ab]\)"), ("classcert", 6, r"class\s+certification"), ("classcert", 4, r"certify\s+(?:a\s+|the\s+)?class"),
    ("classcert", 4, r"(?<!employee-)(?<!employee )numerosity"), ("classcert", 4, r"commonality"), ("classcert", 4, r"typicality"), ("classcert", 3, r"adequacy\s+of\s+representation"),
    ("classcert", 3, r"predominance"), ("classcert", 3, r"superiority"), ("classcert", 4, r"superior\s+to\s+other\s+available\s+methods"),
    ("classcert", 4, r"(?-i:Wal-Mart Stores, Inc\. v\. Dukes)"), ("classcert", 4, r"(?-i:Amchem Prods|Amchem, 521 U\.S\.|v\. Windsor, 521)"), ("classcert", 3, r"(?-i:Comcast Corp\. v\. Behrend)"),
    ("classcert", 3, r"(?-i:Castano)"), ("classcert", 3, r"rigorous\s+analysis"), ("classcert", 3, r"(?-i:Unger v\. Amedisys)"), ("classcert", 2, r"(?-i:Stukenberg)"),
    ("classcert", 3, r"ascertainab"), ("classcert", 3, r"(?-i:v\. Falcon)"), ("classcert", 2, r"(?-i:Berger v\. Compaq)"), ("classcert", 2, r"(?-i:Stirman)"),
    ("classcert", 2, r"(?-i:Madison v\. Chalmette)"), ("classcert", 2, r"(?-i:Mullen v\. Treasure)"), ("classcert", 2, r"(?-i:Feder v\. Elec)"),
    ("classcert", 2, r"(?-i:Flecha)"), ("classcert", 3, r"(?-i:Allison v\. Citgo)"), ("classcert", 1, r"class\s+action"), ("classcert", 1, r"putative\s+class"),
    # Rule 72(a)
    ("mjreview", 7, r"72\s?\(a\)"), ("mjreview", 5, r"clearly\s+erroneous\s+or\s+(?:is\s+)?contrary\s+to\s+law"), ("mjreview", 6, r"636\s?\(b\)\s?\(1\)\s?\(A\)"),
    ("mjreview", 3, r"magistrate\s+judge['’]s\s+(?:order|ruling|decision)"), ("mjreview", 3, r"non-?dispositive"), ("mjreview", 3, r"(?-i:Castillo v\. Frank)"),
    ("mjreview", 2, r"(?-i:Moore v\. Ford Motor)"), ("mjreview", 2, r"(?-i:Merritt v\. Int)"), ("mjreview", 2, r"highly\s+deferential"),
    ("mjreview", 4, r"appeal(?:s|ed)?\s+(?:of|from)\s+(?:a\s+|the\s+)?magistrate\s+judge"), ("mjreview", 2, r"(?-i:Gomez v\. Ford)"),
    # Rule 72(b)
    ("rrreview", 7, r"72\s?\(b\)"), ("rrreview", 6, r"636\s?\(b\)\s?\(1\)\s?\(C\)"), ("rrreview", 3, r"636\s?\(b\)\s?\(1\)(?!\s?\(A\))"),
    ("rrreview", 4, r"(?<!adopting\s)(?<!adopting\sthe\s)report\s+and\s+recommendation(?!,?\s+adopted)"), ("rrreview", 2, r"de\s+novo"), ("rrreview", 3, r"(?:specific|proper|timely)\s+(?:written\s+)?objections?"),
    ("rrreview", 1, r"objection"), ("rrreview", 4, r"(?-i:Douglass v\. United Servs)"), ("rrreview", 2, r"plain\s+error"), ("rrreview", 3, r"(?-i:Thomas v\. Arn)"),
    ("rrreview", 3, r"(?-i:Nettles v\. Wainwright)"), ("rrreview", 3, r"(?-i:Battle v\. U\.S\. Parole)"), ("rrreview", 2, r"(?-i:Koetting)"),
    ("rrreview", 4, r"accept,?\s+reject,?\s+or\s+modify"), ("rrreview", 3, r"unobjected[- ]to"), ("rrreview", 4, r"frivolous,?\s+conclusive,?\s+or\s+general\s+objections"),
    # Bankruptcy appeals
    ("bkappeal", 3, r"bankruptcy\s+court"), ("bkappeal", 6, r"§\s?158\s?\(a\)"), ("bkappeal", 5, r"28\s+U\.\s?S\.\s?C\.\s+§\s?158"),
    ("bkappeal", 3, r"bankruptcy\s+rule\s+80"), ("bkappeal", 2, r"findings\s+of\s+fact\s+(?:are\s+reviewed\s+)?for\s+clear\s+error"),
    ("bkappeal", 2, r"conclusions\s+of\s+law\s+de\s+novo"), ("bkappeal", 2, r"mixed\s+questions\s+of\s+law\s+and\s+fact"), ("bkappeal", 2, r"(?-i:In re Ingram)"),
    ("bkappeal", 2, r"(?-i:In re Gerhardt)"), ("bkappeal", 2, r"(?-i:Jack/Wade)"), ("bkappeal", 2, r"(?-i:In re Dennis)"), ("bkappeal", 2, r"(?-i:In re Perry)"),
    ("bkappeal", 2, r"(?-i:In re Morrison)"), ("bkappeal", 2, r"(?-i:In re ASARCO)"), ("bkappeal", 4, r"bankruptcy\s+appeal"), ("bkappeal", 1, r"bankruptcy\s+code"),
    # Qualified immunity
    ("qi", 7, r"(?<!not\sprotected\sby\s)(?<!not\sentitled\sto\s)qualified\s+immunity"), ("qi", 3, r"(?-i:Harlow v\. Fitzgerald)"), ("qi", 3, r"(?-i:Pearson v\. Callahan)"), ("qi", 3, r"clearly\s+established"),
    ("qi", 3, r"(?-i:al-Kidd)"), ("qi", 2, r"(?-i:Mullenix)"), ("qi", 2, r"(?-i:Saucier v\. Katz)"), ("qi", 2, r"(?-i:Morgan v\. Swanson)"),
    ("qi", 2, r"(?-i:Brown v\. Callahan)"), ("qi", 5, r"plainly\s+incompetent"), ("qi", 2, r"(?-i:Malley v\. Briggs)"), ("qi", 2, r"(?-i:Wesby)"),
    ("qi", 2, r"(?-i:Kisela)"), ("qi", 2, r"(?-i:Anderson v\. Creighton)"), ("qi", 2, r"(?-i:Hope v\. Pelzer)"), ("qi", 2, r"(?-i:Backe v\.)"),
    ("qi", 2, r"(?-i:Carswell v\. Camp)"),
    # Sanctions
    ("sanctions", 5, r"rule\s+11\b(?!\s?(?:\(a\)\s+)?of\s+the\s+rules\s+governing)"), ("sanctions", 4, r"\b11\s?\([bc]\)"), ("sanctions", 2, r"sanction"), ("sanctions", 3, r"(?-i:Cooter & Gell)"),
    ("sanctions", 3, r"(?-i:Thomas v\. Capital Sec)"), ("sanctions", 3, r"(?-i:Childs v\. State Farm)"), ("sanctions", 3, r"safe[- ]harbor"),
    ("sanctions", 4, r"§+\s?1927"), ("sanctions", 2, r"inherent\s+(?:power|authority)"), ("sanctions", 3, r"(?-i:Chambers v\. NASCO)"),
    ("sanctions", 1, r"bad\s+faith"), ("sanctions", 2, r"(?-i:Edwards v\. Gen\. Motors)"), ("sanctions", 2, r"(?-i:Skidmore Energy)"),
    ("sanctions", 2, r"(?-i:Elliott v\. Tilton)"), ("sanctions", 2, r"reasonable\s+inquiry"), ("sanctions", 3, r"\b37\s?\([be]\)"), ("sanctions", 5, r"sanctions?\s+(?:under|pursuant\s+to)\s+(?:federal\s+)?rule\s+(?:of\s+civil\s+procedure\s+)?37"),
    ("sanctions", 5, r"rule\s+37\s+(?:violations?|sanctions?)"), ("sanctions", 2, r"violated\s+(?:a|the|its)\s+(?:court|discovery)\s+order"), ("sanctions", 3, r"spoliation"),
    ("sanctions", 2, r"adverse\s+inference"), ("sanctions", 2, r"(?-i:FDIC v\. Conner)"), ("sanctions", 2, r"(?-i:Goodyear Tire & Rubber Co\. v\. Haeger)"),
    # Rule 41(b)
    ("r41b", 7, r"(?<![\d.])41\s?\(\s?b\s?\)"), ("r41b", 5, r"fail(?:s|ure|ed|ing)?\s+to\s+prosecute"), ("r41b", 4, r"want\s+of\s+prosecution"),
    ("r41b", 3, r"(?-i:Link v\. Wabash)"), ("r41b", 3, r"clear\s+record\s+of\s+delay"), ("r41b", 2, r"contumacious"), ("r41b", 2, r"lesser\s+sanctions?"),
    ("r41b", 3, r"(?-i:Berry v\. CIGNA)"), ("r41b", 2, r"(?-i:Rogers v\. Kroger)"), ("r41b", 2, r"(?-i:Boudwin)"), ("r41b", 2, r"(?-i:McCullough v\. Lynaugh)"),
    ("r41b", 2, r"(?-i:McNeal v\. Papasan)"), ("r41b", 2, r"(?-i:Sealed Appellant)"), ("r41b", 2, r"(?-i:Campbell v\. Wilkinson)"),
    ("r41b", 2, r"(?-i:Gonzalez v\. Firestone)"), ("r41b", 2, r"(?-i:Callip)"), ("r41b", 2, r"(?-i:Bryson v\. United States)"),
    ("r41b", 2, r"(?-i:Millan v\. USAA)"), ("r41b", 2, r"(?-i:Nottingham v\. Warden)"), ("r41b", 3, r"aggravating\s+factors"),
    ("r41b", 2, r"significant\s+periods\s+of\s+total\s+inactivity"), ("r41b", 2, r"stubborn\s+resistance\s+to\s+authority"),
    ("r41b", 2, r"involuntar(?:y|ily)\s+dismiss"),
    # Intervention
    ("intervene", 6, r"rule\s+24\b"), ("intervene", 4, r"\b24\s?\([ab]\)"), ("intervene", 2, r"interven(?:e|tion|or)"), ("intervene", 5, r"intervention\s+as\s+of\s+right"),
    ("intervene", 2, r"as\s+of\s+right"), ("intervene", 5, r"permissive\s+intervention"), ("intervene", 3, r"(?-i:Sierra Club v\. Espy)"),
    ("intervene", 3, r"(?-i:Edwards v\. City of Houston)"), ("intervene", 3, r"(?-i:Brumfield v\. Dodd)"), ("intervene", 2, r"(?-i:Ross v\. Marshall)"),
    ("intervene", 2, r"(?-i:La Union del Pueblo)"), ("intervene", 3, r"(?-i:Stallworth)"), ("intervene", 2, r"(?-i:Glickman)"),
    ("intervene", 3, r"inadequately\s+represented"), ("intervene", 4, r"interest\s+relating\s+to\s+the\s+property\s+or\s+transaction"),
    ("intervene", 3, r"impair\s+or\s+impede"), ("intervene", 2, r"(?-i:Haspel & Davis)"), ("intervene", 2, r"(?-i:Kneeland)"),
    # Abstention
    ("abstain", 5, r"abstention"), ("abstain", 4, r"\babstain"), ("abstain", 5, r"(?-i:Colorado River(?:\s+Water|\s+abstention|\s+doctrine|\s+factors|,\s+424\s+U\.S\.))"), ("abstain", 4, r"(?-i:Burford)"),
    ("abstain", 3, r"(?-i:Younger)"), ("abstain", 3, r"(?-i:Pullman)"), ("abstain", 4, r"(?-i:Brillhart)"), ("abstain", 4, r"(?-i:Wilton v\.)"),
    ("abstain", 3, r"(?-i:Stewart v\. W\. Heritage)"), ("abstain", 3, r"(?-i:Black Sea)"), ("abstain", 3, r"(?-i:Kelly Inv)"),
    ("abstain", 3, r"(?-i:African Methodist)"), ("abstain", 3, r"(?-i:Sherwin-Williams)"), ("abstain", 3, r"(?-i:Trejo)"), ("abstain", 2, r"(?-i:Orix Credit)"),
    ("abstain", 2, r"declaratory\s+judgment\s+act"), ("abstain", 3, r"parallel\s+(?:state\s+)?(?:court\s+)?proceeding"), ("abstain", 2, r"(?-i:Saucier v\. Aviva)"),
    ("abstain", 2, r"(?-i:Sprint Commc)"), ("abstain", 2, r"(?-i:Middlesex)"), ("abstain", 1, r"exceptional\s+circumstances"),
    # Section 1292(b)
    ("interlocutory", 7, r"1292\s?\(b\)"), ("interlocutory", 5, r"controlling\s+question\s+of\s+law"), ("interlocutory", 5, r"substantial\s+ground\s+for\s+difference\s+of\s+opinion"),
    ("interlocutory", 4, r"materially\s+advance\s+the\s+ultimate\s+termination"), ("interlocutory", 4, r"(?-i:Ryan v\. Flowserve)"),
    ("interlocutory", 3, r"(?-i:Clark-Dietz)"), ("interlocutory", 3, r"interlocutory\s+appeal"), ("interlocutory", 2, r"(?-i:Coopers & Lybrand)"),
    ("interlocutory", 2, r"(?-i:Aparicio v\. Swan Lake)"), ("interlocutory", 3, r"no\s+just\s+reason\s+for\s+delay"), ("interlocutory", 2, r"(?-i:PYCA)"),
    ("interlocutory", 2, r"(?-i:Curtiss-Wright)"), ("interlocutory", 2, r"(?-i:Eldredge)"),
    # Rule 54(b) certification of a final judgment on fewer than all claims (an appeal before the case ends, like
    # § 1292(b)); a motion to revise an interlocutory order under the same rule is reconsideration
    ("interlocutory", 5, r"(?:entry\s+of|enter)\s+[\"“]?(?:a\s+)?[\"“]?final\s+judgment\s+as\s+to\s+one\s+or\s+more"),
    ("interlocutory", 5, r"final\s+judgment\s+(?:pursuant\s+to|under)\s+(?:federal\s+)?rule\s+(?:of\s+civil\s+procedure\s+)?54\s?\(b\)"),
    ("interlocutory", 4, r"54\s?\(b\)\s+(?:final\s+)?(?:judgments?|certification)"), ("interlocutory", 4, r"partial\s+final\s+judgment"),
    ("interlocutory", 3, r"piecemeal\s+(?:appeals?|review)"), ("interlocutory", 4, r"hardship\s+or\s+injustice\s+through\s+delay"),
]


try:                                     # the standard library's own regular-expression parser, for literal anchors
    from re import _constants as _RC, _parser as _RP
except ImportError:                      # pragma: no cover - older layouts
    _RC = _RP = None


def _better(a: list, b: list) -> bool:
    return (min(map(len, a)), -len(a)) > (min(map(len, b)), -len(b))


def _required(seq) -> list | None:
    """Lower-case strings, one of which every match of the parsed pattern contains (None when none is known)."""
    best = None
    run: list = []

    def consider(cands):
        nonlocal best
        if cands and (best is None or _better(cands, best)):
            best = cands

    def flush():
        if run:
            consider(["".join(run).lower()])
            run.clear()

    for op, av in seq:
        if op is _RC.LITERAL:
            run.append(chr(av))
            continue
        if op is _RC.AT:
            continue
        flush()
        if op is _RC.SUBPATTERN:
            consider(_required(av[3]))
        elif op is _RC.ATOMIC_GROUP:
            consider(_required(av))
        elif op in (_RC.MAX_REPEAT, _RC.MIN_REPEAT, _RC.POSSESSIVE_REPEAT):
            if av[0] >= 1:
                consider(_required(av[2]))
        elif op is _RC.BRANCH:
            alts: list = []
            for br in av[1]:
                r = _required(br)
                if r is None:
                    alts = []
                    break
                alts.extend(r)
            if alts:
                consider(sorted(set(alts)))
    flush()
    return best


def _anchors(pattern: str):
    """The literal anchors of a feature pattern (see _required), or None."""
    if _RP is None:
        return None
    try:
        r = _required(_RP.parse(pattern, 0))
    except Exception:                    # noqa: BLE001 - an unreadable pattern is simply always run
        return None
    if not r or min(map(len, r)) < 2:
        return None
    return tuple(r)


def _compile_features(feats):
    """Each feature compiled on its own, with the literal anchors that must appear in the lower-cased text for it to
    match: a single alternation of 800 features costs a hundred times more than separate searches."""
    out = []
    for topic, w, pat in feats:
        if pat[:1].isdigit():
            pat = r"(?<![\d.])" + pat          # "Rule 15(a)", not "art. 2315(A)"
        p = pat if pat.startswith("(?-i:") else "(?i:" + pat + ")"
        out.append((re.compile(p), _anchors(p), topic, w))
    return out


FEATURES = _compile_features(_F)


def _anchor_index(feats):
    """anchor -> the features it can start, and the features with no anchor."""
    idx: dict = {}
    free = []
    for i, (_, anchors, _, _) in enumerate(feats):
        if anchors is None:
            free.append(i)
            continue
        for a in anchors:
            idx.setdefault(a, []).append(i)
    return list(idx.items()), free


ANCHOR_INDEX, FREE_FEATURES = _anchor_index(FEATURES)


def _trie_rx(words):
    """One pattern that reports, at each position, the longest of the words starting there. The trie keeps one
    alternative per character at each depth, so a search costs at most the longest word's length per position."""
    trie: dict = {}
    for w in words:
        t = trie
        for ch in w:
            t = t.setdefault(ch, {})
        t[""] = {}

    def build(t):
        alts = [re.escape(ch) + build(t[ch]) for ch in sorted(k for k in t if k)]
        if not alts:
            return ""
        body = alts[0] if len(alts) == 1 else "(?:" + "|".join(alts) + ")"
        return f"(?:{body})?" if "" in t else body

    return re.compile("(?=(" + build(trie) + "))")


_ANCHOR_RX = _trie_rx([a for a, _ in ANCHOR_INDEX])
_ANCHOR_FEATS = dict(ANCHOR_INDEX)
# every anchor found at a position stands for the anchors it contains (the trie reports only the longest)
_ANCHOR_HAS = {a: [b for b in _ANCHOR_FEATS if b in a] for a in _ANCHOR_FEATS}

# Headings that name a standard without naming which one, and headings that turn to the case or set out the facts.
STD_HEAD_RX = re.compile(r"(?i)(?:legal|applicable|governing|relevant|controlling)\s*(?:legal\s*)?standards?|standards?\s*of\s*review|"
                         r"standards?\s*(?:for|governing|applicable|of\s+decision)|\bstandards?\s*$|^\s*the\s+standard|applicable\s+law|"
                         r"governing\s+law|relevant\s+law|^\s*(?:the\s+)?law\s*$|legal\s+framework|legal\s+principles|^\s*(?:the\s+)?standards?\b|"
                         r"law\s+(?:and|&)\s+standards?|^\s*rule\s+\d+[\w()]*\s*standard")
STD_SQUASH = ("LEGALSTANDARD", "STANDARDOFREVIEW", "APPLICABLESTANDARD", "GOVERNINGSTANDARD", "APPLICABLELAW",
              "LEGALSTANDARDS", "STANDARDSOFREVIEW", "APPLICABLELEGALSTANDARD", "GOVERNINGLAW", "RELEVANTLAW")
TURN_HEAD_RX = re.compile(r"(?i)^\s*(?:law\s*(?:and|&)\s*analysis|analysis|discussion|law\s*(?:and|&)\s*discussion|application|"
                          r"conclusion|merits|findings|decision|ruling|reasons|order|discussion\s+and\s+analysis|"
                          r"analysis\s+and\s+discussion)\s*[.:]?\s*$")
TURN_SQUASH = ("LAWANDANALYSIS", "ANALYSIS", "DISCUSSION", "LAWANALYSIS", "LAWANDDISCUSSION", "ANALYSISANDDISCUSSION",
               "DISCUSSIONANDANALYSIS", "CONCLUSION", "APPLICATION")
BG_HEAD_RX = re.compile(r"(?i)background|facts|factual|procedural\s+history|history|present\s+motion|pending\s+motion|"
                        r"parties['’]?\s+(?:arguments|contentions|positions)|arguments|contentions|summary\s+of|introduction|"
                        r"overview|the\s+motions?\b|motions?\s+before|positions|^\s*conclusion")
CONCLUSION_RX = re.compile(r"(?i)^\s*(?:conclusions?|recommendations?|conclusions?\s+and\s+recommendations?)\s*$")
_END_SQUASH = {"CONCLUSION", "CONCLUSIONS", "RECOMMENDATION", "RECOMMENDATIONS", "CONCLUSIONANDRECOMMENDATION",
               "CONCLUSIONSANDRECOMMENDATIONS"}     # "CO NCLUSION"


_HITS_MEMO: dict = {}


def _feature_hits(text: str):
    """(topic, weight, position of the first match) for each feature found in text."""
    got = _HITS_MEMO.get(text)
    if got is None:
        got = _feature_hits_of(text)
        if len(_HITS_MEMO) >= _MEMO_MAX:
            _HITS_MEMO.clear()
        _HITS_MEMO[text] = got
    return got


def _feature_hits_of(text: str):
    low = text.lower()
    cand = set(FREE_FEATURES)
    seen: set = set()
    for m in _ANCHOR_RX.finditer(low):
        g = m.group(1)
        if g and g not in seen:
            seen.add(g)
            for a in _ANCHOR_HAS[g]:
                cand.update(_ANCHOR_FEATS[a])
    out = []
    for i in sorted(cand):
        rx, _, topic, w = FEATURES[i]
        m = rx.search(text)
        if m:
            out.append((topic, w, m.start(), i))
    return out


_LEAD_END_RX = re.compile(r"[.?!][”’\"')\]]*\s")


class TopicScores(dict):
    """Scores by topic key; a key whose standard the passage does not name reads 0.0 (only named keys are stored)."""
    __slots__ = ()

    def __missing__(self, key):
        return 0.0


def _parent_scores(text: str, heading: str = "") -> dict:
    """The scores by broader standard (a narrower standard split from one, SPLITS, reads 0.0): the scores the reader
    cuts sections by. Features in the heading weigh three times; features in the passage's first sentence weigh half
    again as much. Each feature counts once."""
    scores: dict = TopicScores()
    if text:
        m = _LEAD_END_RX.search(text, 40)
        lead = min(len(text), max(160, m.start() + 1 if m else 160))
        for topic, w, at, _ in _feature_hits(text):
            scores[topic] = scores.get(topic, 0.0) + w * (1.5 if at < lead else 1.0)
    _head_scores(scores, heading)
    return scores


def _joined_scores(parts: list, heading: str = "") -> dict:
    """_parent_scores(" ".join(parts), heading), from the parts' own (remembered) features."""
    if len(parts) == 1:
        return _parent_scores(parts[0], heading)
    scores: dict = {}
    first = parts[0] + " "
    m = _LEAD_END_RX.search(first, 40)
    if m is None:
        return _parent_scores(" ".join(parts), heading)
    lead = max(160, m.start() + 1)
    best: dict = {}
    off = 0
    for part in parts:
        for topic, w, at, i in _feature_hits(part):
            if i not in best:
                best[i] = (topic, w, off + at)
        off += len(part) + 1
    for topic, w, at in best.values():
        scores[topic] = scores.get(topic, 0.0) + w * (1.5 if at < lead else 1.0)
    _head_scores(scores, heading)
    return scores


def _head_scores(scores: dict, heading: str) -> None:
    if heading:
        for topic, w, _, _ in _feature_hits(heading):
            scores[topic] = scores.get(topic, 0.0) + 3.0 * w
        if _DISMISS_HEAD_RX.search(heading) and not any(
                k in scores for k in ("r12b1", "r12b2", "r12b3", "r12b5", "r12c", "fnc")):
            scores["r12b6"] = scores.get("r12b6", 0.0) + 6


_UNOPPOSED_RX = re.compile(r"(?i)Local\s+(?:Civil\s+)?Rule\s+7\.5|L\.\s?R\.\s?7\.5|\bLR\s?7\.5|\bunopposed\b|"
                           r"\bno\s+opposition\b|\bfailure\s+to\s+oppose\b|memorandum\s+in\s+opposition")
_DISMISS_HEAD_RX = re.compile(r"(?i)motions?\s+to\s+dismiss|dismissal")


def _best(scores: dict):
    if not scores:
        return None, 0.0, 0.0
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top, s1 = ranked[0]
    s2 = ranked[1][1] if len(ranked) > 1 else 0.0
    return top, s1, s2


# ------------------------------------------------------------------------------------------------ narrower standards

def _w(*alts):
    return tuple((w, re.compile(p, re.I)) for w, p in alts)


# The broader standards' own features, for the narrower standards split from them below.
# A stay of proceedings (Landis): the court's power over its docket, hardship and inequity, parallel proceedings.
_STAY_OWN = _w((5, r"(?-i:Landis)"), (5, r"power\s+to\s+stay\s+proceedings\s+is\s+incidental"),
               (4, r"control\s+the\s+disposition\s+of\s+the\s+causes\s+on\s+its\s+docket"), (3, r"economy\s+of\s+time\s+and\s+effort"),
               (3, r"(?-i:McKnight v\. Blanchard|McKnight, 667)"), (3, r"(?-i:Wedgeworth)"), (3, r"(?-i:Coastal \(Bermuda\))"),
               (2, r"(?-i:Clinton v\. Jones)"), (3, r"hardship\s+or\s+inequity"), (3, r"fair\s+possibility\s+that\s+the\s+stay"),
               (3, r"immoderate"), (3, r"indefinite\s+(?:duration|stay)"), (3, r"(?-i:Ramu)"), (3, r"(?-i:Kordel)"),
               (3, r"parallel\s+criminal|criminal\s+(?:proceeding|case|matter|investigation|prosecution)"),
               (2, r"self-incrimination|fifth\s+amendment"), (2, r"conserv(?:e|ing|ation\s+of)\s+judicial\s+resources"),
               (2, r"(?-i:Greco v\.)"), (2, r"(?-i:Builder['’]s Iron)"), (2, r"(?-i:Colomb)"), (2, r"(?-i:Alcala)"),
               (2, r"(?-i:Tajonera)"), (2, r"(?-i:Wallace v\. Kato)"), (2, r"(?-i:Ind\. State Police)"),
               (2, r"(?-i:Smith v\. Spizzirri)"), (2, r"(?-i:Francisco v\. Stolt)"),
               (2, r"stay\s+(?:all\s+|the\s+|civil\s+|these\s+|further\s+)?proceedings(?!\s+pending\s+(?:an?\s+|the\s+)?appeal)"),
               (3, r"stay\s+(?:this|the)\s+(?:case|matter|action|litigation|suit)(?!\s+pending\s+(?:an?\s+|the\s+)?appeal)"),
               (2, r"pending\s+(?:the\s+)?(?:outcome|resolution|completion|conclusion)\s+of\s+(?:the\s+|a\s+)?(?:arbitration|appraisal|"
                   r"related|criminal|parallel|state)"))
# Class certification (Rule 23(a) and (b)).
_CLASS_OWN = _w((5, r"rule\s+23\s?\(\s?[ab]\s?\)|\b23\s?\(\s?[ab]\s?\)\s?\(\s?\d"), (4, r"class\s+certification"),
                (4, r"certify\s+(?:a\s+|the\s+)?(?:proposed\s+|putative\s+)?class"), (4, r"(?<!employee-)(?<!employee )numerosity"),
                (4, r"commonality"), (4, r"typicality"), (3, r"adequacy\s+of\s+representation"), (3, r"predominan(?:ce|t)"),
                (3, r"superiority|superior\s+to\s+other\s+available\s+methods"), (4, r"(?-i:Wal-Mart Stores, Inc\. v\. Dukes)"),
                (3, r"(?-i:Amchem Prods|Amchem, 521 U\.S\.)"), (3, r"(?-i:Comcast Corp\. v\. Behrend)"), (3, r"(?-i:Castano)"),
                (3, r"rigorous\s+analysis"), (3, r"(?-i:Berger v\. Compaq)"), (2, r"(?-i:Stukenberg)"), (2, r"(?-i:Unger v\. Amedisys)"),
                (2, r"(?-i:v\. Falcon)"), (2, r"(?-i:Madison v\. Chalmette)"), (2, r"(?-i:Mullen v\. Treasure)"), (2, r"(?-i:Feder v\. Elec)"),
                (2, r"(?-i:Flecha)"), (2, r"(?-i:Allison v\. Citgo)"), (3, r"ascertainab"), (2, r"class\s+members?"),
                (2, r"putative\s+class"), (2, r"class\s+action"), (2, r"class\s+representatives?"),
                (3, r"23\s?\(\s?c\s?\)\s?\(\s?[45]\s?\)"), (3, r"23\s?\(\s?g\s?\)"))
# A preliminary injunction or temporary restraining order (Rule 65).
_INJUNCTION_OWN = _w((5, r"preliminary\s+injunct"), (5, r"temporary\s+restraining\s+order"), (3, r"(?-i:\bTRO\b)"), (4, r"rule\s+65"),
                     (4, r"substantial\s+threat\s+(?:that|of)\s+(?:\w+\s+){0,3}irreparabl"), (4, r"threatened\s+injury\s+(?:to\s+the\s+movant\s+)?outweighs"),
                     (4, r"will\s+not\s+disserve\s+the\s+public\s+interest"), (4, r"clearly\s+carried\s+the\s+burden\s+of\s+persuasion"),
                     (3, r"extraordinary\s+and\s+drastic\s+remedy"), (4, r"(?-i:Winter v\. Nat)"), (3, r"(?-i:Canal Auth)"),
                     (3, r"(?-i:Miss(?:issippi|\.) Power & Light)"), (3, r"(?-i:Janvey v\. Alguire)"), (3, r"(?-i:Bluefield Water)"),
                     (3, r"(?-i:Mazurek)"), (2, r"mandatory\s+injunction"), (2, r"status\s+quo"), (2, r"pre-?filing\s+injunctions?"))
# A protective order (Rule 26(c)) or a motion to quash.
_PROTECTIVE_OWN = _w((5, r"protective\s+orders?"), (5, r"annoyance,?\s+embarrassment,?\s+oppression"),
                     (4, r"particular\s+and\s+specific\s+demonstration\s+of\s+fact"), (3, r"stereotyped\s+and\s+conclusory"),
                     (4, r"(?-i:In re Terra)"), (3, r"(?-i:Cazorla)"), (2, r"(?-i:Garcia v\. Prof)"), (2, r"(?-i:Seattle Times)"),
                     (4, r"\bquash"), (4, r"rule\s+45\b|\b45\s?\(\s?d\s?\)"), (3, r"26\s?\(\s?c\s?\)"), (2, r"confidential|trade\s+secrets?"),
                     (2, r"probative\s+value\s+of\s+the\s+information"))
# Rule 11.
_RULE11_OWN = _w((5, r"rule\s+11\b(?!\s?(?:\(a\)\s+)?of\s+the\s+rules\s+governing)"), (4, r"\b11\s?\(\s?[bc]\s?\)"),
                 (3, r"(?-i:Cooter & Gell)"), (3, r"safe[- ]harbor"), (3, r"reasonable\s+inquiry|inquiry\s+reasonable\s+under\s+the\s+circumstances"),
                 (3, r"(?-i:Thomas v\. Capital Sec)"), (3, r"(?-i:Childs v\. State Farm)"), (2, r"(?-i:Skidmore)"),
                 (2, r"(?-i:Whitehead v\. Food Max)"), (2, r"(?-i:Mercury Air)"), (2, r"(?-i:Elliott v\. Tilton)"),
                 (3, r"warranted\s+by\s+existing\s+law"), (2, r"nonfrivolous\s+argument"), (2, r"evidentiary\s+support"),
                 (2, r"improper\s+purpose"), (2, r"objective(?:ly)?\s+(?:standard\s+of\s+)?reasonab"), (2, r"snapshot"),
                 (2, r"deter\s+(?:baseless\s+filings|repetition)"), (2, r"pleading,?\s+written\s+motion,?\s+or\s+other\s+paper"))
# A motion to compel discovery (Rules 26(b)(1) and 37(a)).
_COMPEL_OWN = _w((5, r"motions?\s+to\s+compel(?!\s+arbitration)"), (5, r"26\s?\(\s?b\s?\)\s?\(\s?1\s?\)"), (4, r"\b37\s?\(\s?a\s?\)"),
                 (5, r"proportional\s+to\s+the\s+needs\s+of\s+the\s+case"), (4, r"relevant\s+to\s+any\s+party['’]s\s+claim\s+or\s+defense"),
                 (3, r"scope\s+of\s+discovery"), (3, r"(?-i:Crosby v\. La\. Health)"), (3, r"(?-i:McLeod, Alexander)"),
                 (3, r"(?-i:Merrill v\. Waffle House)"), (4, r"party\s+resisting\s+discovery"), (3, r"rule\s+26\s?\(\s?b\s?\)"),
                 (3, r"rule\s+3[34]\b"))
# Attorney's fees (the lodestar).
_FEES_OWN = _w((6, r"lodestar"), (4, r"reasonable\s+hourly\s+rate"), (4, r"hours\s+reasonably\s+expended"),
               (4, r"(?-i:Johnson v\. Ga(?:\.|eorgia) Highway|Johnson factors)"), (4, r"(?-i:Hensley)"), (3, r"(?-i:Blum v\. Stenson)"),
               (3, r"(?-i:Perdue v\. Kenny)"), (3, r"(?-i:Combs v\. City of Huntington)"), (3, r"(?-i:Black v\. SettlePou)"),
               (3, r"billing\s+judgment"), (3, r"prevailing\s+market\s+rate"), (3, r"(?-i:Saizan)"), (2, r"(?-i:Watkins v\. Fordice)"),
               (2, r"(?-i:Kellstrom)"), (2, r"(?-i:Heidtman)"), (3, r"reasonableness\s+of\s+(?:the\s+)?(?:attorney['’]?s?['’]?\s+)?fees"),
               (3, r"prevailing\s+part(?:y|ies)"), (3, r"\b1988\b"), (2, r"fee[- ]shifting\s+statutes?"))


# Standards split from a broader one: narrower key -> (the broader keys it is split from, its own features, and each
# broader key's own features). The reader cuts sections by the broader standards (_parent_scores); a finished block of a
# broader standard then goes to the narrower one when more of its sentences point to it than to the broader one
# (_split_topic). A sentence points to the standard whose own features weigh more in it; one that names both equally
# ("Rule 54(b) is less exacting than Rule 59(e)") points to neither. Weights were set on the district judges' rulings
# (Dec. 26, 2026): 452 reconsideration blocks, 235 leave-to-amend, 1,236 summary-judgment, 133 sanctions, and 91
# transfer, forum non conveniens, and venue blocks, read by hand where the vote was close.
SPLITS = {
    "r59e": (("recon",),
             _w((5, r"59\s?\(\s?e\s?\)"), (3, r"\brule\s+59\b(?!\s?\()"),
                (4, r"alter\s+or\s+amend\s+(?:a|the|its|their|his|her)?\s*(?:final\s+)?judgment"), (2, r"(?-i:Templet)"),
                (3, r"\b28\s+days\b|twenty-eight\s+days"), (4, r"correctness\s+of\s+(?:a|the)\s+judgment"),
                (2, r"(?-i:Schiller v\. Physicians)"), (2, r"(?-i:Simon v\. United States)"), (2, r"(?-i:Waltman)"),
                (2, r"(?-i:Demahy)"), (2, r"(?-i:Rosenzweig)")),
             {"recon": _w((5, r"54\s?\(\s?b\s?\)"), (3, r"interlocutory"), (3, r"revise[sd]?\s+at\s+any\s+time"),
                          (4, r"(?-i:Austin v\. Kroger)"), (4, r"any\s+reason\s+it\s+deems\s+sufficient"),
                          (3, r"free\s+to\s+reconsider"), (3, r"inherent\s+procedural\s+power"), (2, r"(?-i:Contango)"),
                          (2, r"(?-i:McClendon)"), (2, r"(?-i:Cabal v\. Brennan)"),
                          (3, r"before\s+the\s+entry\s+of\s+(?:a\s+)?(?:final\s+)?judgment"))}),
    "r16b4": (("amend",),
              _w((5, r"16\s?\(\s?b\s?\)"), (3, r"scheduling\s+order"), (3, r"(?-i:S ?& ?W Enters)"), (2, r"(?-i:Squyres)"),
                 (3, r"(?-i:Reliance Ins\. Co\. v\. La\. Land)"), (2, r"(?-i:Filgueira)"), (2, r"(?-i:Geiserman)"),
                 (2, r"(?-i:Sw\. Bell Tel)"), (2, r"(?-i:Meaux Surface)"), (2, r"(?-i:Shepherd v\. City of Shreveport)"),
                 (2, r"(?-i:Fahim)"), (2, r"(?-i:Marathon Fin)"), (2, r"(?-i:Batiste v\. Lewis)"), (2, r"(?-i:Springboards)"),
                 (2, r"(?-i:Hernandez v\. Mario)"), (2, r"(?-i:Sapp v\. Mem)"), (4, r"reasonably\s+be\s+met\s+despite"),
                 (3, r"despite\s+the\s+diligence"), (3, r"availability\s+of\s+a\s+continuance"), (2, r"good\s+cause"),
                 (3, r"good\s+cause\s+to\s+modify"), (3, r"judge['’]s\s+consent"), (2, r"deadlines?"),
                 (2, r"importance\s+of\s+the\s+(?:amendment|modification|testimony)")),
              {"amend": _w((5, r"15\s?\(\s?a\s?\)"), (3, r"\brule\s+15\b(?!\s?\()"), (4, r"freely\s+give"),
                           (3, r"justice\s+so\s+requires"), (4, r"(?-i:Foman)"), (3, r"undue\s+delay"), (3, r"futil"),
                           (3, r"dilatory\s+motive"), (3, r"repeated\s+failures?\s+to\s+cure"), (2, r"undue\s+prejudice"),
                           (3, r"bias\s+in\s+favor"), (2, r"substantial\s+reason"), (2, r"(?-i:Jones v\. Robinson)"),
                           (2, r"(?-i:Smith v\. EMC)"), (2, r"(?-i:Lyn-Lea)"), (2, r"(?-i:Stripling)"),
                           (2, r"(?-i:Jacobsen v\. Osborne)"), (2, r"(?-i:Mayeaux)"), (2, r"(?-i:Wimm v\.)"),
                           (2, r"(?-i:Dussouy)"), (2, r"(?-i:Martin[’']s Herend)"), (2, r"(?-i:Thomas v\. Chevron)"),
                           (2, r"not\s+automatic"))}),
    "r56d": (("r56",),
             _w((6, r"56\s?\(\s?d\s?\)"), (6, r"56\s?\(\s?f\s?\)(?=.{0,200}?(?:discovery|continuance|affidavit))"),
                (4, r"facts\s+essential\s+to\s+justify"), (3, r"(?-i:Raby v\. Livingston)"), (3, r"(?-i:Beattie v\. Madison)"),
                (3, r"(?-i:Am\. Family Life|Am\. Fam\. Life)"), (3, r"(?-i:Culwell)"), (3, r"(?-i:McKay v\. Novartis)"),
                (3, r"specified\s+(?:facts|reasons)"), (3, r"plausible\s+basis\s+for\s+believ"), (2, r"additional\s+discovery"),
                (3, r"defer\s+consider"), (2, r"vague\s+assertions"), (2, r"(?-i:Biles v\. Gremillion)"),
                (2, r"(?-i:Access Telecom)"), (2, r"(?-i:Wichita Falls)"), (2, r"(?-i:Bailey v\. KS Mgmt)"),
                (2, r"(?-i:Adams v\. Travelers)"), (2, r"(?-i:Curtis v\. Anthony)")),
             {"r56": _w((3, r"56\s?\(\s?[ac]\s?\)"), (3, r"genuine\s+(?:dispute|issue)"), (3, r"material\s+fact"),
                        (3, r"(?-i:Celotex)"), (3, r"(?-i:Liberty Lobby)"), (3, r"(?-i:Matsushita)"),
                        (3, r"(?-i:Little v\. Liquid Air)"), (2, r"scintilla"), (2, r"metaphysical"), (2, r"reasonable\s+jury"),
                        (2, r"light\s+most\s+favorable"), (2, r"credibility\s+determinations"), (2, r"(?-i:Delta & Pine)"),
                        (2, r"(?-i:Ragas)"), (2, r"conclusory\s+allegations"), (2, r"burden\s+of\s+proof\s+at\s+trial"),
                        (2, r"absence\s+of\s+evidence"), (2, r"(?-i:Lujan v\. Nat)"),
                        (2, r"entitled\s+to\s+(?:a\s+)?judgment\s+as\s+a\s+matter\s+of\s+law"))}),
    "spoliation": (("sanctions",),
                   _w((5, r"spoliat"), (4, r"adverse\s+inference"), (5, r"37\s?\(\s?e\s?\)"),
                      (4, r"electronically\s+stored\s+information"), (3, r"duty\s+to\s+preserve"), (3, r"(?-i:Guzman v\. Jones)"),
                      (3, r"(?-i:Rimkus)"), (3, r"(?-i:Whitt v\. Stephens)"), (3, r"(?-i:King v\. Ill(?:inois|\.) Cent)"),
                      (3, r"(?-i:Condrey)"), (2, r"(?-i:Herster)"), (2, r"(?-i:Ashton v\. Knight)"),
                      (3, r"destr(?:uction|oy(?:ed|s)?)\s+(?:of\s+)?(?:the\s+)?evidence"), (2, r"(?-i:Port of S\. La)"),
                      (2, r"(?-i:Coastal Bridge)"), (2, r"(?-i:Russell v\. Univ)"), (2, r"(?-i:Caparotta)"),
                      (3, r"intent\s+to\s+deprive"), (2, r"(?-i:Vick v\. Tex)"), (2, r"(?-i:Brewer v\. Dowling)"),
                      (2, r"(?-i:Consol(?:idated)? Aluminum)"), (2, r"preserv(?:e|ation)"), (2, r"bad\s+conduct")),
                   {"sanctions": _w((5, r"rule\s+11\b"), (4, r"\b11\s?\(\s?[bc]\s?\)"), (3, r"(?-i:Cooter & Gell)"),
                                    (3, r"safe[- ]harbor"), (4, r"§+\s?1927|\b1927\b"), (3, r"(?-i:Chambers v\. NASCO)"),
                                    (3, r"reasonable\s+inquiry"), (4, r"37\s?\(\s?b\s?\)"), (4, r"41\s?\(\s?b\s?\)"),
                                    (3, r"contumacious"), (3, r"lesser\s+sanctions"), (3, r"(?-i:Thomas v\. Capital Sec)"),
                                    (3, r"(?-i:Childs v\. State Farm)"), (2, r"(?-i:Skidmore)"), (2, r"(?-i:Elliott v\. Tilton)"),
                                    (2, r"vexatious"), (2, r"frivolous"), (2, r"(?-i:Goodyear Tire)"),
                                    (2, r"failure\s+to\s+prosecute"), (2, r"(?-i:FDIC v\. Conner)"), (2, r"discovery\s+order"))}),
    "fsc": (("transfer", "fnc", "r12b3"),
            _w((5, r"forum[- ]selection"), (4, r"(?-i:Atlantic Marine)"), (3, r"(?-i:Bremen)"), (3, r"(?-i:Haynsworth)"),
               (3, r"(?-i:Carnival Cruise)"), (3, r"(?-i:Weber v\. PACT)"), (3, r"(?-i:Barnett v\. DynCorp)"), (2, r"(?-i:Ginter)"),
               (2, r"(?-i:Calix-Chacon)"), (3, r"preselected\s+forum"), (3, r"(?:presumptively|prima\s+facie)\s+valid"),
               (3, r"fraud\s+(?:or|and)\s+overreaching"), (2, r"(?:mandatory|permissive)\s+(?:and\s+enforceable\s+)?(?:forum|FSC|clause)"),
               (2, r"(?-i:PCL Civil)"), (2, r"(?-i:Mitsui)"), (2, r"(?-i:Stewart Org)"), (2, r"(?-i:In re Rolls Royce)"),
               (2, r"(?-i:Kevlin)"), (2, r"(?-i:Al Copeland)")),
            {"transfer": _w((4, r"convenience\s+of\s+(?:the\s+)?parties"), (4, r"(?-i:In re Volkswagen)"),
                            (4, r"clearly\s+more\s+convenient"), (3, r"relative\s+ease\s+of\s+access"), (3, r"compulsory\s+process"),
                            (3, r"cost\s+of\s+attendance"), (3, r"court\s+congestion"), (3, r"localized\s+interests"),
                            (2, r"(?-i:In re Radmax)"), (2, r"(?-i:Horseshoe)"), (2, r"(?-i:Peteet)"), (2, r"(?-i:Van Dusen)"),
                            (3, r"(?:might|could)\s+have\s+been\s+brought"), (2, r"(?-i:In re Clarke)"), (2, r"(?-i:In re TikTok)"),
                            (2, r"(?-i:Defense Distributed)"), (2, r"(?-i:In re Planned Parenthood)")),
             "fnc": _w((4, r"available\s+and\s+adequate"), (4, r"adequate\s+alternative\s+forum"), (4, r"(?-i:Piper Aircraft)"),
                       (3, r"(?-i:Gulf Oil)"), (3, r"(?-i:DTEX)"), (3, r"(?-i:McLennan)"), (3, r"(?-i:Vasquez v\. Bridgestone)"),
                       (3, r"(?-i:Saqui)"), (3, r"(?-i:Sinochem)"), (2, r"(?-i:Kempe)"), (2, r"(?-i:Dickson Marine)")),
             "r12b3": _w((4, r"improper\s+venue"), (4, r"\b1391\b"), (3, r"\b1406\b"), (4, r"12\s?\(\s?b\s?\)\s?\(\s?3\s?\)"),
                         (2, r"wrong\s+(?:venue|division)"), (2, r"(?-i:Ambraco)"))}),
    # a stay pending appeal (Nken; Hilton v. Braunskill; Rule 62; Bankruptcy Rule 8007; Appellate Rule 23(c)), also when it
    # was read as class certification (a stay pending a Rule 23(f) appeal) or as an injunction (Rule 62(d))
    "stayappeal": (("stay", "classcert", "injunction"),
                   _w((6, r"stay(?:s|ed|ing)?\s+(?:of\s+(?:the\s+|its\s+|this\s+)?(?:judgment|execution|order|release)\s+)?pending\s+"
                          r"(?:an?\s+|the\s+|its\s+|their\s+|his\s+|her\s+)?(?:interlocutory\s+)?appeal"),
                      (5, r"(?-i:Nken)"), (4, r"(?-i:Hilton v\. Braunskill|Hilton, 481 U\.S\.)"), (3, r"(?-i:Ruiz v\. Estelle, 650|Ruiz, 650 F\.2d)"),
                      (5, r"strong\s+showing\s+that\s+(?:he|she|it|they|the\s+\w+)\s+(?:is|are)\s+likely\s+to\s+succeed"),
                      (4, r"irreparably\s+injured\s+absent\s+a\s+stay"), (4, r"stay\s+will\s+substantially\s+injure"),
                      (4, r"substantial\s+case\s+on\s+the\s+merits"), (3, r"serious\s+legal\s+question"), (2, r"balance\s+of\s+(?:the\s+)?equities"),
                      (5, r"\brule\s+62\b|\b62\s?\(\s?[a-d]\s?\)"), (5, r"\b8007\b"),
                      (5, r"appellate\s+procedure\s+23\s?\(\s?c\s?\)|app(?:\.|ellate)\s+(?:p\.|proc(?:edure|\.)?)\s+23\b"),
                      (4, r"supersedeas"), (4, r"stay\s+does\s+not\s+follow\s+automatically"),
                      (3, r"not\s+(?:a\s+)?matter\s+of\s+right,?\s+even\s+if\s+irreparable"), (5, r"23\s?\(\s?f\s?\)"),
                      (3, r"release[sd]?\s+(?:of\s+(?:a|the)\s+(?:habeas\s+)?(?:prisoner|petitioner)\s+)?pending\s+(?:the\s+)?appeal|"
                          r"continue\s+custody|enlarge\s+(?:the\s+)?(?:prisoner|petitioner|him|her)"),
                      (2, r"(?-i:Woodfox)"), (3, r"(?-i:Thomas v\. Bryant)"), (3, r"(?-i:Plaquemines Par(?:ish|\.) v\. Chevron)"),
                      (2, r"(?-i:Wildmon)"), (2, r"(?-i:Arnold v\. Garlock)"), (2, r"(?-i:Weingarten Realty)"), (2, r"\b1291\b"),
                      (2, r"pend[ae]nt\s+appellate\s+jurisdiction"), (3, r"collateral\s+order\s+doctrine"),
                      (2, r"divest(?:s|ed)?\s+(?:the\s+)?(?:district\s+)?court\s+of\s+(?:its\s+)?(?:control|jurisdiction)"),
                      (2, r"(?:during|pending)\s+(?:the\s+)?(?:pendency\s+of\s+(?:the|an?)\s+)?appeal"), (2, r"(?-i:In re Miranne)")),
                   {"stay": _STAY_OWN, "classcert": _CLASS_OWN, "injunction": _INJUNCTION_OWN}),
    # a stay of discovery until a dispositive motion or other preliminary question is decided (Petrus; Landry; Fujita),
    # also when it was read as a protective order (Rule 26(c))
    "staydisc": (("stay", "protective"),
                 _w((5, r"stay(?:ing|s|ed)?\s+(?:of\s+)?(?:all\s+|further\s+)?discovery|discovery\s+(?:should|may|must|will|shall)\s+be\s+stayed|"
                        r"discovery\s+stay"),
                    (4, r"preliminary\s+questions\s+that\s+may\s+dispose\s+of\s+the\s+case"), (4, r"(?-i:Petrus)"),
                    (3, r"(?-i:Landry v\. Air Line|Landry, 901 F\.2d)"), (3, r"(?-i:Fujita)"), (3, r"supervise\s+(?:and\s+stay\s+)?discovery"),
                    (3, r"(?-i:Whitener v\. PLIVA)"),
                    (3, r"pending\s+(?:the\s+)?(?:resolution|disposition|outcome)\s+of\s+(?:the\s+|a\s+|its\s+|their\s+)?(?:pending\s+)?"
                        r"(?:dispositive\s+motions?|motions?\s+to\s+dismiss|motions?\s+for\s+summary\s+judgment)"),
                    (2, r"without\s+aiding\s+the\s+resolution"), (2, r"(?-i:Von Drake)"), (2, r"(?-i:Glazer['’]s Wholesale)")),
                 {"stay": _STAY_OWN, "protective": _PROTECTIVE_OWN}),
    # approval of a settlement of a class action (Rule 23(e)) or of FLSA claims (Lynn's Food; the Reed factors)
    "settlement": (("classcert",),
                   _w((6, r"23\s?\(\s?e\s?\)"), (4, r"fair,?\s+reasonable,?\s+and\s+adequate"), (3, r"fair\s+and\s+reasonable"),
                      (4, r"(?-i:Reed v\. Gen(?:eral|\.) Motors)"), (4, r"bona\s+fide\s+dispute"), (4, r"(?-i:Lynn['’]s Food)"),
                      (3, r"(?:preliminary|final)\s+approval"), (3, r"(?-i:Cotton v\. Hinton)"), (3, r"(?-i:Parker v\. Anderson)"),
                      (2, r"(?-i:Maher v\. Zapata)"), (2, r"(?-i:DeHoyos)"), (2, r"(?-i:Klein v\. O['’]Neal)"), (2, r"(?-i:Ayers v\. Thompson)"),
                      (3, r"fraud\s+or\s+collusion"), (3, r"arm['’]s[- ]length"), (2, r"(?-i:Newby v\. Enron)"), (2, r"(?-i:Union Asset Mgmt)"),
                      (2, r"(?-i:Jones v\. Singing River)"), (2, r"(?-i:Martin v\. Spring Break)"),
                      (3, r"approv(?:e|al\s+of|ing)\s+(?:a|the|any)\s+(?:class\s+|collective\s+|proposed\s+|FLSA\s+)?settlements?"),
                      (2, r"settlement\s+agreements?"), (2, r"stage\s+of\s+the\s+proceedings\s+and\s+the\s+amount\s+of\s+discovery"),
                      (2, r"probability\s+of\s+(?:the\s+)?(?:plaintiffs['’]\s+)?success"), (2, r"range\s+of\s+possible\s+recovery"),
                      (3, r"strong\s+presumption\s+in\s+favor\s+of\s+(?:finding\s+(?:a\s+)?)?settlement"),
                      (3, r"(?:compromis|settl)\w*\s+(?:of\s+)?(?:an?\s+)?FLSA\s+claims?|FLSA\s+(?:claims?\s+)?(?:may|can(?:not)?)\s+"
                          r"(?:be\s+)?(?:settled|compromised|waived)")),
                   {"classcert": _CLASS_OWN}),
    # a collective action under the FLSA (29 U.S.C. § 216(b)): notice, conditional certification, decertification
    "flsa": (("classcert",),
             _w((5, r"collective\s+actions?"), (5, r"\b216\s?\(\s?b\s?\)"), (4, r"(?-i:Swales)"), (3, r"(?-i:Lusardi)"),
                (4, r"conditional(?:ly)?\s+certif"), (3, r"(?-i:\bFLSA\b)|fair\s+labor\s+standards\s+act"), (3, r"similarly\s+situated"),
                (3, r"opt[- ]in"), (3, r"decertif"), (2, r"(?-i:Hoffmann-La Roche)"), (2, r"(?-i:Mooney v\. Aramco)"),
                (2, r"(?-i:Sandoz v\. Cingular)"), (2, r"(?-i:Loy v\. Rehab)"), (2, r"(?-i:Genesis Healthcare)"), (2, r"(?-i:Roussell)"),
                (2, r"overtime"), (2, r"(?-i:Meza v\. Intelligent)"),
                (2, r"notice\s+to\s+(?:potential|putative|prospective)\s+(?:opt-in\s+)?(?:plaintiffs|members|class)")),
             {"classcert": _CLASS_OWN}),
    # sanctions for failure to obey a discovery order (Rule 37(b)), also when read as a motion to compel or for fees
    "r37b": (("sanctions", "compel", "fees"),
             _w((6, r"37\s?\(\s?b\s?\)"), (5, r"fail(?:s|ed|ure)?\s+to\s+obey\s+(?:an?\s+|the\s+|its\s+)?(?:court\s+|discovery\s+)?order"),
                (4, r"(?:violat\w*|disobe\w*|obey|comply(?:ing)?\s+with|noncompliance\s+with)\s+(?:(?:a|the|its|any|this|their|two|prior|"
                    r"several|multiple|repeated|(?:the|this)\s+court['’]s)\s+)*discovery\s+orders?"), (3, r"(?-i:Conner)"), (3, r"(?-i:Smith & Fuller)"), (3, r"(?-i:Batson v\. Neal Spelce)"),
                (2, r"(?-i:Chilcutt)"), (2, r"(?-i:Bluitt)"), (2, r"(?-i:Pressey)"), (2, r"(?-i:Nat(?:ional|['’]l) Hockey League)"),
                (2, r"(?-i:Moore v\. CITGO)"), (2, r"(?-i:Tollett)"), (2, r"(?-i:Prince v\. Poulos)"),
                (3, r"willful(?:ness)?\s+or\s+bad\s+faith"), (2, r"contumacious"), (2, r"lesser\s+sanctions?"),
                (2, r"clear\s+record\s+of\s+delay"),
                (3, r"sanctions?\s+(?:under|pursuant\s+to)\s+(?:federal\s+)?rule\s+(?:of\s+civil\s+procedure\s+)?37(?!\s?\(\s?[acdef])"),
                (3, r"rule\s+37\s+(?:violations?|sanctions?)"), (2, r"deterrent\s+value"), (2, r"attributable\s+to\s+the\s+client"),
                (2, r"(?:disobedient|offending)\s+party")),
             {"sanctions": _RULE11_OWN, "compel": _COMPEL_OWN, "fees": _FEES_OWN}),
    # sanctions under 28 U.S.C. § 1927 or the court's inherent power (bad faith), also when read as attorney's fees
    "s1927": (("sanctions", "fees"),
              _w((6, r"§+\s?1927|section\s+1927"), (5, r"multipl(?:y|ies|ied|ying)\s+the\s+proceedings"),
                 (4, r"unreasonabl[ey]\s+and\s+vexatious"), (3, r"vexatious"),
                 (5, r"inherent\s+(?:power|authority)\s+to\s+(?:sanction|impose\s+sanctions|assess|award|shift)"),
                 (3, r"inherent\s+(?:power|authority)"), (4, r"(?-i:Chambers v\. NASCO|Chambers, 501 U\.S\.)"),
                 (3, r"(?-i:Goodyear Tire|Goodyear, 581 U\.S\.)"), (3, r"(?-i:Roadway Express)"),
                 (3, r"(?-i:Procter & Gamble Co\. v\. Amway|Procter, 280 F\.3d)"), (2, r"(?-i:Edwards v\. Gen(?:eral|\.) Motors)"),
                 (2, r"(?-i:Lawyers Title)"), (2, r"(?-i:Bryant v\. Mil)"), (2, r"(?-i:Vanderhoff)"), (2, r"(?-i:Crowe v\. Smith)"),
                 (2, r"(?-i:Toon v\. Wackenhut)"), (2, r"(?-i:FDIC v\. Maxxam)"),
                 (3, r"bad\s+faith,?\s+vexatious(?:ly)?,?\s+wanton(?:ly)?"),
                 (3, r"reckless\s+disregard\s+of\s+(?:the\s+|his\s+|her\s+)?duty\s+owed\s+to\s+the\s+court"),
                 (3, r"threshold\s+for\s+the\s+use\s+of\s+inherent\s+power"), (2, r"abuse[sd]?\s+(?:of\s+)?the\s+judicial\s+process"),
                 (2, r"compensatory\s+rather\s+than\s+punitive"), (2, r"(?-i:Natural Gas Pipeline)"), (2, r"(?-i:Gonzalez v\. Fresenius)"),
                 (2, r"(?-i:Matta v\. May)"), (2, r"(?-i:Hogue v\. Royse City)")),
              {"sanctions": _RULE11_OWN, "fees": _FEES_OWN}),
}
SPLIT_OF = {}                     # broader key -> the narrower keys split from it
for _k, (_ps, _, _) in SPLITS.items():
    for _p in _ps:
        SPLIT_OF.setdefault(_p, []).append(_k)

# A Rule 54(b) section that judges the motion by the Rule 59(e) standards ("courts in this district evaluate Rule 54(b)
# motions to reconsider interlocutory orders under the same standards that govern Rule 59(e) motions") states the 59(e)
# grounds as the 54(b) standard: after that sentence, a sentence that names Rule 59(e) still points to Rule 54(b).
_BORROW_RX = re.compile(r"(?:same|similar)\s+(?:legal\s+)?(?:standards?|considerations|factors|criteria|analysis)|"
                        r"standards?\s+(?:applicable\s+to|that\s+govern|governing)\s+(?:a\s+)?(?:motions?\s+(?:under|pursuant\s+to)\s+)?"
                        r"(?:Federal\s+)?Rule\s+59|looks?\s+to\s+(?:the\s+)?(?:standards?|considerations|factors)|"
                        r"guided\s+by\s+(?:the\s+)?(?:standards?|considerations)", re.I)
_INTERLOC_RX = re.compile(r"54\s?\(\s?b\s?\)|interlocutory", re.I)


def _split_weights(text: str, child: str, parent: str):
    """(the narrower standard's own features, the broader one's) weighed in text."""
    _, own, theirs = SPLITS[child]
    return (sum(w for w, rx in own if rx.search(text)), sum(w for w, rx in theirs[parent] if rx.search(text)))


def _split_votes(texts, heading: str, child: str, parent: str):
    """Sentences pointing to the narrower standard and to the broader one; the heading counts as two sentences."""
    cv = pv = 0
    borrowed = False
    for t in texts:
        c, p = _split_weights(t, child, parent)
        if child == "r59e" and not borrowed and cv <= pv and _BORROW_RX.search(t) and (pv or _INTERLOC_RX.search(t)):
            borrowed = True
            pv += 1
            continue
        if c > p and not borrowed:
            cv += 1
        elif p > c:
            pv += 1
    if heading:
        c, p = _split_weights(heading, child, parent)
        if c > p:
            cv += 2
        elif p > c:
            pv += 2
    return cv, pv


def _sibling_votes(texts, heading: str, a: str, b: str):
    """Sentences pointing to narrower standard a and to narrower standard b, by their own features (the heading
    counts as two sentences)."""
    own_a, own_b = SPLITS[a][1], SPLITS[b][1]
    va = vb = 0
    for t, n in [(t, 1) for t in texts] + ([(heading, 2)] if heading else []):
        x = sum(w for w, rx in own_a if rx.search(t))
        y = sum(w for w, rx in own_b if rx.search(t))
        if x > y:
            va += n
        elif y > x:
            vb += n
    return va, vb


def _split_topic(b) -> str:
    """The standard a finished block states: a narrower standard split from the block's (SPLITS) when more of its
    sentences point to the narrower one, else the block's own. When the sentences point to two narrower standards
    split from the same one (a dismissal under Rule 37(b) that also names § 1927), the one more of them point to by
    the two standards' own features wins; on a tie, the one with the larger margin over the broader standard."""
    texts = [u.text for pu in b.paras for u in pu]
    cands = []
    for child in SPLIT_OF.get(b.topic, ()):
        cv, pv = _split_votes(texts, b.heading, child, b.topic)
        # the heading alone does not make a block the narrower standard's: one of its sentences must point to it
        if cv > pv and any(c > p for c, p in (_split_weights(t, child, b.topic) for t in texts)):
            cands.append((cv - pv, child))
    if not cands:
        return b.topic
    cands.sort(key=lambda c: -c[0])
    best = cands[0][1]
    for _, other in cands[1:]:
        va, vb = _sibling_votes(texts, b.heading, best, other)
        if vb > va:
            best = other
    return best


def topic_scores(text: str, heading: str = "") -> dict:
    """Score a passage for each standard in TOPICS (a TopicScores: every topic key reads its score, 0.0 when the passage
    does not name it). Features in the heading weigh three times; features in the passage's first sentence weigh half
    again as much. Each feature counts once. A narrower standard split from a broader one (SPLITS) outscores the broader
    one when its own features weigh more in the passage than the broader one's."""
    scores = _parent_scores(text, heading)
    both = f"{text} {heading}" if heading else text
    for child, (parents, _, _) in SPLITS.items():
        par = max((p for p in parents if scores.get(p)), key=lambda p: scores[p], default=None)
        if par is None:
            continue
        c, p = _split_weights(both, child, par)
        if c > p:
            scores[child] = scores[par] + c - p
    return scores


# Under a heading naming the first topic, a block scored as one of these is the first topic's.
FAMILY = {"r12b1": {"remand"}, "remand": {"r12b1"}, "r12c": {"r12b6"}, "r56": {"jmol"}}

# Topics another standard's section states as part of itself (a Rule 12(c) section states the 12(b)(6) standard).
ABSORB = {
    "amend": {"r12b6"},
    "r12c": {"r12b6"},
    "r12b6": {"amend", "r12b5"},
    "r56": {"jmol"},
    "joinder": {"remand"},
    "default": {"r12b6"},
    "newtrial": {"jmol"},
    "jmol": {"newtrial", "r56"},
    "recon": {"r60b", "r56", "r12b6"},
    "r60b": {"recon"},
    "injunction": {"stay"},
    "qi": {"r12b6", "r56"},
    "mjreview": {"compel", "protective", "sanctions"},
    "rrreview": {"r12b6", "r56", "r12b1"},
    "fees": {"sanctions"},
    "sanctions": {"fees"},
    "limine": {"daubert"},
    "daubert": {"limine"},
    "transfer": {"r12b3", "fnc"},
    "fnc": {"transfer"},
    "r12b3": {"transfer"},
    "compel": {"protective"},
    "protective": {"compel"},
    "interlocutory": {"recon"},
}
ISSUE_LEADS = True     # look for a standard at the head of a section on one of the case's issues
POSITION_LEADS = True  # a lead block may open after the paragraphs that state the parties' positions
LEAD_OPENS = True      # a lead block's first paragraph names a standard in its first 400 characters
# a standard another absorbs is split off when its paragraph does not name the first at all (the diversity standard
# after the improper-joinder standard)
_ABSORB_NAMED = {"joinder": {"remand"}}
# a standard a section commonly absorbs that a paragraph states in full, on its own, stands as its own block: the Rule
# 12(b)(6) standard after the reconsideration standard ("Here, the Court is asked to reconsider its order on a Rule
# 12(b)(6) motion to dismiss. ... “To survive a motion to dismiss, a complaint must contain ...”"), once the paragraphs
# before it have stated the reconsideration standard itself
_ABSORB_FULL = {"recon": {"r12b6", "r56"}}
# a paragraph that opens on the substantive law of the claim before the court, after the standard
_CLAIM_LAW_RX = re.compile(r"(?:In\s+an?\s+[\w\s,-]{3,60}?\s+(?:case|action|claim)\s+u\s?nder\s+|U\s?nder\s+)"
                           r"(?:Louisiana|Texas|Mississippi|maritime|general\s+maritime|federal)\s+law,?\s+"
                           r"(?:in\s+an?\s+[\w\s-]{3,40}?(?:case|action|claim),\s+)?(?:the\s+)?"
                           r"(?:claimant|plaintiffs?|employee|seaman)\s+(?:must|bears?)\b")
FULL_MIN = 21.0
_HEAD_YIELDS = {"limine": "daubert"}   # a heading's topic that gives way to the standard its text states
_ROLE_WORD_RX = re.compile(r"\b(?:[Pp]laintiffs?|[Dd]efendants?|[Mm]ovants?|[Pp]etitioners?|[Rr]espondents?|[Ii]ntervenors?|"
                           r"[Cc]laimants?|[Gg]overnment|[Pp]art(?:y|ies)|[Ii]nsurers?|[Dd]ebtors?|[Aa]ppellants?|"
                           r"[Aa]ppellees?|They|He|She)\b")
# a paragraph on the briefing ("In opposition, ...", "In their reply, ...")
_BRIEF_OPEN_RX = re.compile(r"(?:In\s+(?:opposition|response|reply|support|(?:its|his|her|their)\s+(?:opposition|response|"
                            r"reply|motion|memorandum|brief|supplemental\s+memorandum)|(?:a|the|its|his|her|their)\s+"
                            r"sur-?(?:sur-?)?repl(?:y|ies)))\b")
_POSITION_RX = re.compile(
    r"\b(?:argu(?:es?|ed|ing)|conten(?:ds?|ded|ding)|asserts?|asserted|asserting|moves?|moved|moving|respon(?:ds?|ded)|"
    r"repl(?:y|ies|ied)|oppos(?:es?|ed|ing)|maintains?|maintained|urges?|urged|insists?|insisted|counters?|countered|"
    r"seeks?|sought|seeking|requests?|requested|avers?|averred|submits?|submitted|posits?|disputes?|disputed|"
    r"concedes?|conceded|objects?|objected)\b")
PARA_MIN = 4.0         # a paragraph names a standard at this score
SPLIT_MIN = 7.0        # a paragraph opens a second standard at this score
LEAD_MIN = 6.0         # the first paragraph of a 'lead' block


# ------------------------------------------------------------------------------------------------ blocks


_GENERIC_HEAD_WORDS = re.compile(r"(?i)\b(?:legal|standards?|of|review|law|laws|applicable|governing|relevant|controlling|"
                                 r"the|and|principles|framework|analysis|discussion|general|generally|overview|"
                                 r"background|statement|for|decision)\b|[^\w]+")


# Topics a paragraph on a standard mentions in passing, so that the paragraph is not cut there ("Whether a plaintiff
# will be able to offer sufficient proof ... is more appropriate in the context of a motion for summary judgment").
_TURN_ABSORB = {"r12b6": {"r56"}, "joinder": {"r12b6"}, "bkappeal": {"interlocutory"}, "interlocutory": {"bkappeal"},
                "remand": {"joinder"}}
_TURN_RUN = 4


_COMBINED_HEAD_RX = re.compile(r"(?i)analysis|discussion|application")
# an authority: a reporter citation, a statute, a rule, or a short form
_CITED_RX = re.compile(r"\d\s?(?:U\.\s?S\.|S\.\s?Ct\.|L\.\s?Ed|F\.(?:\s?(?:2d|3d|4th|Supp|App’x|App'x|R\.D\.))?|So\.\s?(?:2d|3d)?|"
                       r"B\.\s?R\.|WL|N\.E\.|N\.W\.|S\.E\.|S\.W\.|P\.\s?(?:2d|3d))\s|U\.\s?S\.\s?C|Fed(?:eral|\.)?\s?R(?:ules?|\.)|FED\.|"
                       r"\bRules?\s+\d|Procedure\s+\d|Evidence\s+\d|\bLa\.|\bLA\.|\bId\.|\bid\.|\barts?\.\s?\d|\bArts?\.\s?\d|"
                       r"\bArticle\s+\d|§|\bv\.\s")
_CITE_KEY_RX = re.compile(r"\b(\d{1,4})\s(U\.\s?S\.|S\.\s?Ct\.|F\.\s?(?:2d|3d|4th|Supp\.(?:\s?[23]d)?|App’x|App'x)|F\.|"
                          r"So\.\s?(?:2d|3d)|B\.\s?R\.|WL)\s(\d{1,7})")


def _cite_keys(b) -> set:
    """The reporter citations a block's sentences give ("504 U.S. 555")."""
    out = set()
    for pu in b.paras:
        for u in pu:
            if any(c.isdigit() for c in u.text):
                for m in _CITE_KEY_RX.finditer(u.text):
                    out.add((m.group(1), m.group(2).replace(" ", ""), m.group(3)))
    return out


def _restates(keys: set, headed: set) -> bool:
    """A block restates a standard stated earlier when it cites nothing, or when half its citations are the earlier
    statement's."""
    return not keys or 2 * len(keys & headed) >= len(keys)


# Standards whose sub-sections take up the claims, not parts of the standard ("Defamation" under "Rule 12(b)(6)")
_NO_INHERIT = {"r12b6", "r12c", "r56", "jmol", "newtrial", "rrreview", "mjreview", "other"}


def _inherit(topic):
    return None if topic in _NO_INHERIT else topic


def _unit_turn(us: list, topic: str, terms: set = frozenset()):
    """The unit where a paragraph that states one standard turns to a second standard, or None."""
    if len(us) < 3 or not topic or topic == "other":
        return None
    scs = [_parent_scores(u.text) for u in us]
    for j in range(1, len(us) - 1):
        t2, s1, _ = _best(scs[j])
        run = False
        if t2 == topic:
            # a sentence that names a standard it is commonly absorbed into as strongly as its own ("Where a party
            # has been improperly joined, neither the lack of complete diversity nor § 1441(b)(2) ...")
            t2, s1 = max(((k, v) for k, v in scs[j].items() if k != topic and _absorbed(topic, k)),
                         key=lambda kv: kv[1], default=(None, 0.0))
            if s1 < scs[j].get(topic, 0):
                continue
        if not t2 or t2 == topic or s1 < 2 or t2 in FAMILY.get(topic, ()):
            continue
        if _absorbed(topic, t2):
            # a mention in passing does not cut the paragraph; four sentences or more on the second standard, the
            # most of what follows, do (the improper-joinder standard after the removal standard)
            on = sum(1 for sc in scs[j:] if sc.get(t2, 0) >= 2 and sc.get(t2, 0) >= sc.get(topic, 0))
            if on < _TURN_RUN or 2 * on < len(us) - j:
                continue
            run = True
        if max(sc.get(t2, 0) for sc in scs[j:]) < 6 or is_specific(us[j].text, terms):
            continue
        if 3 * sum(1 for u in us[j:] if is_specific(u.text, terms)) > len(us) - j:
            continue
        pre: dict = {}
        for sc in scs[:j]:
            for k, v in sc.items():
                pre[k] = pre.get(k, 0) + v
        suf: dict = {}
        for sc in scs[j:]:
            for k, v in sc.items():
                suf[k] = suf.get(k, 0) + v
        # what comes before the turn barely names the second standard, or names it only beside its own in every
        # sentence ("The standard of review for a motion to dismiss under Rule 12(b)(1) is the same as that for a
        # motion to dismiss pursuant to Rule 12(b)(6).")
        before_ok = pre.get(t2, 0) < 0.3 * pre.get(topic, 0) or \
            (pre.get(t2, 0) < 0.4 * pre.get(topic, 0) and all(sc.get(topic, 0) > 0 for sc in scs[:j]))
        if len(us) - j >= 2 and pre.get(topic, 0) >= PARA_MIN and suf.get(t2, 0) >= SPLIT_MIN and \
                suf.get(topic, 0) < (0.5 if run else 0.3) * suf[t2] and before_ok:
            return j
    return None


def _lead_turn(b, terms: set = frozenset()):
    """(the second standard, the units that state it) where a block's first paragraph opens on a second standard
    and turns to the block's own, or None."""
    us = b.paras[0] if b.paras else []
    if len(us) < 4 or b.method == "lead" or _parent_scores("", b.heading).get(b.topic, 0):
        return None              # under a heading that names the block's standard, the opening is part of it
    t0 = _best(_parent_scores(" ".join(u.text for u in us[:2])))[0]
    if not t0 or t0 in (b.topic, "other") or t0 in FAMILY.get(b.topic, ()) or _absorbed(b.topic, t0):
        return None
    j = _unit_turn(us, t0, terms)
    if j is None or j < 2 or _best(_parent_scores(" ".join(u.text for u in us[j:])))[0] != b.topic:
        return None
    if 2 * sum(1 for u in us[:j] if is_specific(u.text, terms)) >= j:
        return None
    return t0, us[:j]


def _absorbed(topic: str, t2: str) -> bool:
    return t2 in ABSORB.get(topic, ()) or topic in ABSORB.get(t2, ()) or t2 in _TURN_ABSORB.get(topic, ())


def _generic_head(text: str) -> bool:
    """Does a heading name a standard without naming its subject ("Legal Standard", "Standards of Law")?"""
    return not _GENERIC_HEAD_WORDS.sub("", text).strip("_ ")


# a heading that states the Court's finding by its negation ("No Clearly Established Right", "No Constitutional
# Violation", "NO GENUINE DISPUTE OF MATERIAL FACT")
_FINDING_HEAD_RX = re.compile(r"(?i)(?:no|not)\s+(?![-–])\S")


# a heading that names the standard's application ("Application of the Rule 12(c) Standard", whose paragraphs on claim
# splitting and New York contract law had been read as Judge Guidry's Rule 12(c) section) or states a finding about the
# standard ("The bankruptcy court applied the correct legal standard.") heads the analysis
_APPLIED_HEAD_RX = re.compile(r"(?i)^\W*(?:[ivx\d]+[.)]\s*|[a-z][.)]\s+)?(?:application\s+of|applying)\b|"
                              r"\bappl(?:ied|ies)\s+(?:the|a|an)\b")


def _heading_kind(text: str) -> str:
    """'std' (names a standard), 'turn' (analysis), 'bg' (facts, arguments, conclusion), 'topic' (names a motion
    or rule), or 'issue'."""
    sq = _squash(text)
    t = text.strip()
    if CONCLUSION_RX.match(t) or sq in _END_SQUASH:
        return "end"
    if STD_HEAD_RX.search(t) or any(sq.startswith(k) or sq.endswith(k) for k in STD_SQUASH) or sq.endswith("STANDARD") or \
            sq.endswith("STANDARDS"):
        return "turn" if _APPLIED_HEAD_RX.search(t) else "std"
    if TURN_HEAD_RX.match(t) or sq in TURN_SQUASH:
        return "turn"
    if BG_HEAD_RX.search(t) and len(t) < 70:
        return "bg"
    if _FINDING_HEAD_RX.match(t):
        return "issue"          # the Court's finding on an issue ("No Clearly Established Right")
    sc = _parent_scores("", t)
    top, s1, _ = _best(sc)
    if top and s1 >= 9:
        return "topic"
    return "issue"


_ISSUE_VERB_RX = re.compile(r"\b(?:is|are|was|were|has|have|had|does|do|did|should|must|may|will|cannot|can|fails?|failed|"
                            r"grants?|denies|lacks?|states?|satisfies|satisfied|applies|apply|bars?|barred|precludes?|"
                            r"warrants?|warranted|exists?|prescribed|preempts?|preempted)\b")


_ROLE_POSS_RX = re.compile(r"\b(?:Plaintiff|Defendant|Movant|Petitioner|Respondent|Intervenor|Claimant|Insurer)s?['’]")


def _names_standard(heading: str, terms: set) -> bool:
    """Does a heading that names a motion or rule name only the standard ("Rule 12(b)(6)", "Rule 11 Sanctions"),
    rather than state an issue of the case ("The Court has personal jurisdiction over United Pool.")?"""
    h = heading.strip()
    if h.endswith(".") and len(h.split()) > 4 or _ISSUE_VERB_RX.search(h) or len(h.split()) > 9 or _ROLE_POSS_RX.search(h):
        return False
    hf = _fold(h)
    return not any(len(t) > 3 and _fold(t) in hf for t in terms)


def _note_kinds(doc: Doc) -> dict:
    """Each footnote's kind: 'auth' (only citations to authority, read back into the sentence it supports), 'record',
    or 'text'. An "Id." footnote takes the kind of the footnote before it."""
    kinds: dict = {}
    prev = "text"
    for n in sorted(doc.footnotes):
        t = doc.footnotes[n]
        ss = sentences(t)
        lead = []
        for s in ss:
            k = cite_kind(s)
            if not k:
                break
            lead.append((s, k))
        if not lead:
            kinds[n] = ("text", "")
            prev = "text"
            continue
        ks = [k for _, k in lead]
        first = lead[0][0].lstrip()
        if first.startswith(("Id.", "id.")) and len(ks) == 1:
            kind = prev if prev in ("auth", "record") else "text"
        elif "record" in ks and "auth" not in ks:
            kind = "record"
        elif "record" in ks:
            kind = "mixed"
        else:
            kind = "auth"
        kinds[n] = (kind, " ".join(s for s, _ in lead))
        prev = "auth" if kind in ("auth",) else ("record" if kind in ("record", "mixed") else "text")
    return kinds


_BARE_ID_RX = re.compile(r"(?:Id|id|Ibid|ibid)\.?(?:,?\s+at\s+(\*?\d[\d\-–,\s*]*?))?\s*")
_LAST_PIN_RX = re.compile(r"(?:\bat\s+|,\s*)(\*?\d[\d\-–]*)\s*$")
_LOWER_FIRST_RX = re.compile(r"(?:Id\.|Ibid\.?|See\b|Cf\.|But\b|Accord\b|Compare\b|Contra\b|E\.g\.)")
_KEEP_PERIOD = {"id", "ibid", "seq", "supp"}


def _pin_of(cite: str):
    m = _LAST_PIN_RX.search(_strip_parens(cite.rstrip(".").rstrip()))
    return m.group(1).replace(" ", "") if m else None


def _join_note_cites(cites: list) -> str:
    """Citation footnotes that land at the end of one sentence (Judge St. John's notes on each phrase: "... statements”21
    or “naked assertion[s]”22 devoid of “further factual enhancement”23"): one citation sentence, its parts joined by
    semicolons, an "Id." that only repeats the citation before it left out ("Iqbal, 556 U.S. at 678; Twombly, 550 U.S.
    at 557.")."""
    parts: list = []
    if len(cites) > 1:
        # A note that cites without a signal goes before notes that open with one (rule 1.3), so that a joined string
        # does not put its authority under the other note's signal (Judge Vitter's notes 24, "See Joiner ...", and 25,
        # "Moore ...", on one sentence).
        def opens_with_signal(c):
            first = c.strip()
            return bool(SIGNAL_RX.match(first)) or bool(_BARE_ID_RX.match(first)) or first[:3] in ("Id.", "id.")
        cites = [c for c in cites if not opens_with_signal(c)] + [c for c in cites if opens_with_signal(c)]
    for c in cites:
        for s in sentences(c):
            s = s.strip()
            if not s:
                continue
            body = s
            if s.endswith("."):
                last = s[:-1].rsplit(None, 1)[-1].lstrip("(“\"").lower() if s[:-1].strip() else ""
                if last not in _KEEP_PERIOD:
                    body = s[:-1].rstrip()
            bare = _BARE_ID_RX.fullmatch(body)
            if parts and bare:
                pin = bare.group(1).replace(" ", "").rstrip(",") if bare.group(1) else None
                if pin is None or pin == _pin_of(parts[-1]):
                    continue          # "Id." repeating the citation before it
            if parts and _LOWER_FIRST_RX.match(body):
                body = body[0].lower() + body[1:]
            parts.append(body)
    if not parts:
        return ""
    out = "; ".join(parts)
    return out if out.endswith(".") else out + "."


_ENDS_SENTENCE_RX = re.compile(r"[.?!][”’\"')\]]*\s*$")
# a note that only completes a case name in the text ("in Daubert v. Merrell Dow Pharms., Inc.3 and Kumho Tire Co. v.
# Carmichael.4", notes "509 U.S. 579 (1993)." and "526 U.S. 137 (1999).")
_BARE_NOTE_RX = None
_NAME_WORD_OK = {"of", "the", "and", "for", "de", "du", "la", "&", "ex", "rel.", "et", "al.", "d/b/a", "in", "re", "on"}


def _bare_note(cite: str) -> bool:
    global _BARE_NOTE_RX
    if _BARE_NOTE_RX is None:
        _BARE_NOTE_RX = re.compile(r"\A\d{1,4}\s+" + REPORTER + r"\.?\s+\d{1,5}(?:,\s*\d[\d\-–]*)?(?:\s*\([^()]{0,60}\d{4}\))?\.?\Z")
    return bool(_BARE_NOTE_RX.match(cite.strip()))


def _name_before(text: str, off: int) -> bool:
    """Does a case name ("Daubert v. Merrell Dow Pharms., Inc.", "West v. Butler,") end where the marker stood?"""
    seg = text[max(0, off - 160):off].rstrip(",")
    k = seg.rfind(" v. ")
    if k < 0:
        return False
    after = seg[k + 4:].split()
    if not after or len(after) > 10 or not after[0][:1].isupper():
        return False
    for w in after:
        if not (w[:1].isupper() or w[:1].isdigit() or w.lower() in _NAME_WORD_OK):
            return False
        if w[-1:] in "?!;:" or (w.endswith(".") and w is not after[-1] and _sentence_period(w)):
            return False
    before = seg[:k].split()
    return bool(before) and (before[-1][:1].isupper() or before[-1].lower() in _NAME_WORD_OK)


def _sentence_period(w: str) -> bool:
    """Does the period that ends word w end a sentence (it is not an abbreviation's)?"""
    core = w.rstrip(".").lstrip("“\"‘'([")
    if not core or "." in core or len(core) == 1:
        return False
    return core.lower() not in ABBR and core.lower().rstrip("’'s") not in ABBR


def _name_insert(text: str, off: int, cite: str):
    """(offset, text) that completes the case name before off with the note's cite."""
    c = cite.strip().rstrip(".").rstrip()
    pre, post = text[:off], text[off:]
    if pre.endswith(","):
        return off - 1, ", " + c
    if pre.endswith(".") and _sentence_period(pre.split()[-1]):
        return off - 1, ", " + c
    if not post.strip() or re.match(r"\s+[A-Z“\"‘]", post):
        return off, ", " + c + "."
    if post[:1] in ",.;:)":
        return off, ", " + c
    return off, ", " + c + ","


def _units_of(p: Para, doc: Doc, nkinds: dict, words: _Words, inline: bool) -> list:
    """The paragraph's units, with citation footnotes read back in, each with its page."""
    text = p.text
    inserts = []      # (offset, text, number)
    if inline and p.notes:
        bounds = None
        for off, n in p.notes:
            kind, cites = nkinds.get(n, ("text", ""))
            if kind != "auth" or not cites:
                continue
            if bounds is None:
                bounds = [0]
                pos = 0
                for s in sentences(text):
                    k = text.find(s, pos)
                    pos = k + len(s)
                    bounds.append(pos)
            if _bare_note(cites) and _name_before(text, off):
                at, ins = _name_insert(text, off, cites)
                inserts.append((at, ins, n, True))
                continue
            at = next((b for b in bounds if b >= off), len(text))
            inserts.append((at, cites, n, False))
    if inserts:
        out, pos, shift_map = [], 0, []
        added = 0
        groups: dict = {}
        for at, cites, n, named in sorted(inserts, key=lambda x: (x[0], x[3])):
            groups.setdefault((at, named), []).append((cites, n))
        for at, named in sorted(groups):
            g = groups[(at, named)]
            if named:
                ins = g[0][0]
                for j, (_, n) in enumerate(g):
                    shift_map.append((at + added, len(ins) if j == 0 else 0, n))
                out.append(text[pos:at])
                out.append(ins)
                added += len(ins)
                pos = at
                continue
            cites = g[0][0] if len(g) == 1 else _join_note_cites([c for c, _ in g])
            if not _ENDS_SENTENCE_RX.search(cites):
                cites = cites.rstrip() + "."      # a note without its final period ("Fed. R. Civ. Proc. 15(a)(2)")
            out.append(text[pos:at])
            ins = " " + cites
            for j, (_, n) in enumerate(g):
                shift_map.append((at + added, len(ins) if j == 0 else 0, n))
            out.append(ins)
            added += len(ins)
            pos = at
        out.append(text[pos:])
        aug = "".join(out)
    else:
        aug, shift_map = text, []
    if words is not None:
        aug = repair_words(aug, words)
    units = split_units(aug)
    res = []
    pos = 0
    for u in units:
        k = aug.find(u, pos)
        if k < 0:
            k = pos
        pos = k + len(u)
        # back to an offset in the paragraph's own text
        orig = k - sum(ln for at, ln, _ in shift_map if at < k)
        page = p.page
        for off, pg in p.breaks:
            if off <= orig:
                page = pg
        notes = tuple(n for at, ln, n in shift_map if k <= at < k + len(u))
        q = -1
        for qs in p.quotes:
            if orig < qs < orig + len(u):
                head = p.text[qs:qs + 12]           # (repair_words may have moved the offset a little)
                q = u.find(head, max(0, qs - orig - 8)) if head else -1
                break
        res.append(Unit(text=u, page=page, notes=notes, qstart=q))
    return res


def _cut_at_turn(units: list, terms: set) -> list:
    """A block's last paragraph without the units from a turn to the case ("Here, it is facially apparent ...") on,
    when most of what follows the turn is about the case; the law stated just after the turn stays
    (_law_after_turn)."""
    for k in range(1, len(units)):
        if _HERE_RX.match(_prose(units[k].text)):
            rest = [is_specific(u.text, terms) for u in units[k:]]
            if sum(rest) * 3 >= 2 * len(rest):
                return units[:k] + _law_after_turn(units, k, terms)
            break
    # or from the first unit about the case after which most units are about the case, when the law comes before it
    # (a sentence on a precedent's facts, "Before trial, the defendant filed a motion in limine ...", is no turn)
    spec = [is_specific(u.text, terms) for u in units]
    for k in range(1, len(units)):
        if spec[k]:
            rest = spec[k:]
            if sum(spec[:k]) * 3 > k:
                break
            if sum(rest) * 3 >= 2 * len(rest):
                return units[:k] + _law_after_turn(units, k, terms)
    return units


# the most units about the case a run of law may follow, and the most units of law kept after them
_TURN_SKIP, _TURN_KEEP = 2, 3


def _law_after_turn(units: list, k: int, terms: set) -> list:
    """The units of law that follow one or two sentences about the case at units[k] ("Here, nothing in the record
    demonstrates that Defendant Bourgeois served his sanctions motion .... The Fifth Circuit has made clear that
    “[t]he plain language of the rule indicates that this notice and opportunity prior to filing is mandatory.” Id."):
    at most _TURN_KEEP units, each stating a rule with its citation, none about the case. The skipped units cite
    nothing, so an "Id." after them keeps its authority. The next unit about the case ends them."""
    j = k
    while j < len(units) and j - k < _TURN_SKIP and is_specific(units[j].text, terms):
        u = units[j]
        if _CITED_RX.search(u.text) or RECORD_RX.search(u.text) or u.notes:
            return []
        j += 1
    out: list = []
    while j < len(units) and len(out) < _TURN_KEEP and not is_specific(units[j].text, terms):
        u = units[j]
        if not _CITED_RX.search(u.text) or len(_prose(u.text).split()) < 8 or not _RULE_OPEN_RX.match(u.text) or \
                _APPLIES_RX.search(_prose(u.text)):
            break
        out.append(u)
        j += 1
    return out


# words of a sentence that applies the law ("The first factor of the Rule 16(b)(4) analysis therefore weighs against
# granting leave.")
_APPLIES_RX = re.compile(r"(?i)\b(?:therefore|thus|accordingly|hence|consequently|weighs?|weighed|weighing|"
                         r"satisfied|met|fails?|failed|warrants?|warranted)\b")


def _law_run(units: list, terms: set, need: float):
    """(first, end) of the longest run of at least three units on the law, none about the case, that names a standard
    at score need; else None."""
    best = None
    k, n = 0, len(units)
    while k < n:
        if is_specific(units[k].text, terms):
            k += 1
            continue
        j = k
        while j < n and not is_specific(units[j].text, terms):
            j += 1
        # at least two of its sentences name a standard: other law that one standard's sentence closes ("A
        # perpetrator under § 1595(a) is .... Under Rule 9(b), knowledge may be alleged generally.") is not a run
        if j - k >= 3 and (best is None or j - k > best[1] - best[0]) and \
                sum(1 for u in units[k:j] if _best(_parent_scores(u.text))[1] > 0) >= 2 and \
                _best(_parent_scores(" ".join(u.text for u in units[k:j])))[1] >= need:
            best = (k, j)
        k = j
    return best


def _general_prefix(units: list, terms: set):
    """The opening units of a paragraph that states the law before it turns to the case, when at least two units of
    law come first and they name a standard; else None."""
    k = 0
    while k < len(units) and not is_specific(units[k].text, terms):
        k += 1
    if k < 2 or k == len(units):
        return None
    if _best(_parent_scores(" ".join(u.text for u in units[:k])))[1] < LEAD_MIN:
        return None
    return units[:k]


_LEAD_CONNECTIVE_RX = re.compile(r"\A\s*(?:Thus|Therefore|Accordingly|Hence),?\s+")


def _law_lead(units: list, terms: set) -> bool:
    """Does a paragraph open on one sentence of a standard, with its citation and the standard named at LEAD_MIN, and
    then turn to the case in every sentence after it?"""
    if len(units) < 2 or is_specific(units[0].text, terms) or not all(is_specific(u.text, terms) for u in units[1:]):
        return False
    u = units[0]
    if not (_CITED_RX.search(u.text) or u.notes) or _APPLIES_RX.search(_LEAD_CONNECTIVE_RX.sub("", _prose(u.text), 1)):
        return False
    return _best(_parent_scores(u.text))[1] >= LEAD_MIN


def _trim_lead(units: list, terms: set) -> list:
    """A block's first paragraph without the units about the case that open it, when what follows states the law
    ("Plaintiffs do not request leave to amend .... While the Court will “freely give leave when justice so requires,”
    leave to amend “is by no means automatic.” ...")."""
    k = 0
    while k < len(units) and is_specific(units[k].text, terms):
        k += 1
    if k == 0 or k == len(units):
        return units
    rest = [is_specific(u.text, terms) for u in units[k:]]
    if len(rest) >= 2 and sum(rest) * 3 <= len(rest):
        return units[k:]
    if len(rest) == 1 and not rest[0] and _CITED_RX.search(units[k].text):
        return units[k:]      # one sentence of law, with its citation, after the opening on the case
    return units


# the opening of a sentence that states a rule (a quotation of it, or the rule, statute, or courts as its subject)
_RULE_OPEN_RX = re.compile(r"(?:[“\"]|Under\s|Rules?\s|Fed(?:eral|\.)\s|Section\s|§|Courts\s|District\s+courts\s|"
                           r"A\s+(?:district\s+)?court\s|The\s+(?:Fifth\s+Circuit|Supreme\s+Court|law\s)|"
                           r"In\s+(?:determining|deciding|evaluating|assessing|considering)\s|"
                           r"When\s+(?:deciding|determining|considering|evaluating|ruling)\s|"
                           r"To\s+(?:survive|prevail|establish|obtain|state)\s|The\s+Court\s+considers\s+the\s+following\s)")


# a party's pro se status ("Plaintiff is proceeding pro se.") and the rule for pro se pleadings ("pro se complaints are
# held to less stringent standards than formal pleadings drafted by lawyers")
_PRO_SE_STATUS_RX = re.compile(r"(?i)\bpro\s+se\b|\bwithout\s+counsel\b|\bself[- ]represented\b|\bunrepresented\b")
_PRO_SE_RX = re.compile(r"(?i)\bpro\s+se\b")
_LENIENT_RX = re.compile(r"(?i)less\s+stringent|liberal(?:ly)?\s+constru|constru(?:e|ed|es|ing)\s+liberally|"
                         r"evaluated\s+liberally|not\s+exempt|lenien(?:t|cy)|Haines\s+v\.\s+Kerner")


def _pro_se_rule(units: list, terms: set) -> bool:
    """Do the units state the rule for pro se pleadings, with its citation, none of them about the case?"""
    if not units or any(is_specific(u.text, terms) for u in units):
        return False
    txt = " ".join(u.text for u in units)
    return bool(_LENIENT_RX.search(txt) and _PRO_SE_RX.search(txt) and _CITED_RX.search(txt))


def _pro_se_close(units: list, terms: set):
    """(first, end) of the units of a paragraph that closes a standard with the rule for pro se pleadings: the whole
    paragraph, or all but an opening sentence on the party's status ("In the instant case, Plaintiff is proceeding
    pro se. “While pro se complaints are held to less stringent standards ...”"); else None."""
    if _pro_se_rule(units, terms):
        return (0, len(units))
    if len(units) >= 2 and len(units[0].text) <= 160 and _PRO_SE_STATUS_RX.search(units[0].text) and \
            _pro_se_rule(units[1:], terms):
        return (1, len(units))
    return None


def _para_specific(units: list, terms: set) -> bool:
    if not units:
        return False
    spec = [is_specific(u.text, terms) for u in units]
    if spec[0] and _HERE_RX.match(_prose(units[0].text)) and (
            len(spec) < 4 or 2 * sum(spec[1:]) >= len(spec) - 1 or spec[1] or
            _best(_parent_scores(units[1].text))[1] < PARA_MIN):
        return True     # "Here, ..." opens the application, unless the law follows it ("The Court first addresses
                        # Zaghia's motion for sanctions under Rule 11. Rule 11, subdivision (b) ... states ...")
    n = sum(spec)
    if spec == [True, False] and len(units[1].text) >= 2 * len(units[0].text) and _CITED_RX.search(units[1].text) and \
            _RULE_OPEN_RX.match(units[1].text) and _best(_parent_scores(units[1].text))[1] >= LEAD_MIN:
        return False    # one sentence on the case leads into the rule, quoted with its citation ("As the removing
                        # party, Cellco has not shown .... “The law is clear that a case filed in state court may be
                        # removed to federal court only by ‘the defendant ....’” Valencia v. ...)
    return n * 2 > len(spec) or (spec[0] and n * 2 >= len(spec))


def standard_blocks(doc: Doc, title: str = "", inline_notes: bool = True) -> list:
    """Every standard block in the ruling (see the module docstring)."""
    paras = doc.paras
    if not paras:
        return []
    terms = _MemoTerms(_case_terms(doc, title))
    words = _Words(lambda: _counts(" ".join(p.text for p in paras[:400])))
    nkinds = _note_kinds(doc) if inline_notes and doc.footnotes else {}
    cache: dict = {}

    def units(i):
        u = cache.get(i)
        if u is None:
            u = cache[i] = _units_of(paras[i], doc, nkinds, words, inline_notes)
        return u

    scache: dict = {}

    def ptext(i):
        """The paragraph's text with its citation footnotes ("Fed. R. Civ. P. 16(b)(4).") read back in."""
        p = paras[i]
        if not (nkinds and p.notes):
            return p.text
        add = [nkinds[n][1] for _, n in p.notes if nkinds.get(n, ("", ""))[0] == "auth" and nkinds[n][1]]
        return p.text + " " + " ".join(add) if add else p.text

    def pparts(i):
        """ptext(i) in parts, the paragraph's text and its footnotes' citations, whose features are read once each."""
        t = ptext(i)
        p = paras[i]
        return [t] if t is p.text else [p.text, t[len(p.text) + 1:]]

    def pscore(i):
        s = scache.get(i)
        if s is None:
            s = scache[i] = _joined_scores(pparts(i))
        return s

    tcache: dict = {}

    def tscore(i):
        """The paragraph's own words' scores: whether a paragraph opens or carries on a standard is read from its
        text; the footnotes' citations then help name the standard."""
        if not (nkinds and paras[i].notes):
            return pscore(i)
        s = tcache.get(i)
        if s is None:
            s = tcache[i] = _parent_scores(paras[i].text)
        return s

    cut: dict = {}            # paragraph -> (first, end) of the units that state the law, when only a run does

    ocache: dict = {}

    def opens_law(i):
        """Does a paragraph about the case open with the law ("Under Rule 55(c), ... These factors are not exclusive
        .... Here, the Court finds good cause ...")? Its opening units may end a block."""
        got = ocache.get(i)
        if got is None:
            got = ocache[i] = _general_prefix(units(i), terms) is not None and _para_specific(units(i), terms)
        return got

    def opens(i):
        """Does the paragraph open on a standard (a standard's feature in its first 400 characters)?"""
        return _best(_parent_scores(paras[i].text[:400]))[1] >= 2

    def opens_after_case(i):
        """Does the law the paragraph states after its opening sentences on the case open on a standard
        ("Plaintiff asks ... Defendant reasons .... Under Federal Rule of Civil Procedure 15(a)(2), ...")?"""
        us = units(i)
        j = 0
        while j < len(us) and is_specific(us[j].text, terms):
            j += 1
        if j == 0 or j >= len(us):
            return False
        return _best(_parent_scores(us[j].text))[1] >= 2

    def position(i):
        """Does the paragraph state a party's position on the motion ("In opposition, Prest argues that ...")?"""
        if paras[i].kind != "p" or ("IT IS" in paras[i].text and _DECREE_START_RX.search(paras[i].text)):
            return False
        us = units(i)
        if not us:
            return False
        head = us[0].text[:240]
        if not _BRIEF_OPEN_RX.match(head):
            # a party, by role or by name, as the subject of "argues", "moves", "seeks", ...
            m = _POSITION_RX.search(head)
            if not m or m.start() > 100:
                return False
            before = head[:m.start()]
            if "ourt" in before or not (_ROLE_WORD_RX.search(before) or any(t in before for t in terms)):
                return False
        return is_specific(us[0].text, terms) and _para_specific(us, terms) and not opens_law(i)

    heads = [i for i, p in enumerate(paras) if p.kind == "h"]
    kinds = {i: _heading_kind(paras[i].text) for i in heads}
    # inside the analysis, "Governing Law" or "Applicable Law" heads a choice of law, not a standard
    turn_lvl = None
    for i in heads:
        lvl = paras[i].level
        if turn_lvl is not None and lvl <= turn_lvl:
            turn_lvl = None
        if kinds[i] == "turn":
            turn_lvl = lvl
        elif turn_lvl is not None and kinds[i] == "std" and not re.search(r"(?i)standard", paras[i].text):
            kinds[i] = "issue"
    blocks: list = []
    used: set = set()

    def section_end(h):
        lvl = paras[h].level
        for j in range(h + 1, len(paras)):
            if paras[j].kind == "h" and (paras[j].level <= lvl or kinds[j] in ("turn", "end")):
                return j
        return len(paras)

    def ancestor_topic(h, least=9):
        lvl = paras[h].level
        for j in range(h - 1, -1, -1):
            if paras[j].kind == "h" and paras[j].level < lvl:
                t, s1, _ = _best(_parent_scores("", paras[j].text))
                if t and s1 >= least:
                    return t
                lvl = paras[j].level
                if lvl <= 1:
                    break
        return None

    def under_bg(h):
        lvl = paras[h].level
        for j in range(h - 1, -1, -1):
            if paras[j].kind == "h" and paras[j].level < lvl:
                if kinds[j] == "bg":
                    return True
                lvl = paras[j].level
                if lvl <= 1:
                    break
        return False

    def child_heads(h, end):
        return [j for j in range(h + 1, end) if paras[j].kind == "h"]

    def run_blocks(a, b, heading, hkind, method, parent_topic=None, lead=False, stop=False):
        """Blocks from the general paragraphs in paras[a:b] (no headings inside). With lead or stop, the blocks
        end at the first paragraph about the case after the opening one."""
        for k in range(a, b):
            if paras[k].kind == "p" and "IT IS" in paras[k].text[:160] and _DECREE_START_RX.match(paras[k].text):
                b = k              # the decree: what follows it is the order's close
                break
        i = a
        found = []
        tails: set = set()
        if lead and POSITION_LEADS:
            # the parties' positions first ("Defendants move to strike Ross, arguing ..." / "In opposition, Prest
            # argues ..."), then the law: the block may open after them
            k = a
            while k < b and k - a < 4 and position(k):
                k += 1
            if k > a and k < b and paras[k].kind == "p" and not _para_specific(units(k), terms) and \
                    not is_specific(units(k)[0].text, terms) and _best(tscore(k))[1] >= LEAD_MIN and \
                    any(_CITED_RX.search(u.text) for u in units(k)[:2]):
                a = i = k
            elif hkind == "issue":
                # or a longer run on the case that ends with the parties' positions ("Plaintiffs retained Arno
                # Bommer ... Defendants seek to preclude Bommer ... In a sur-surreply, ...") before a paragraph that
                # opens on the standard ("A district court has discretion to admit or exclude expert testimony ...")
                k = a
                while k < b and k - a < 10 and paras[k].kind == "p" and _para_specific(units(k), terms) and \
                        not opens_law(k):
                    k += 1
                if k - a >= 3 and k < b and position(k - 1) and position(k - 2) and paras[k].kind == "p" and \
                        not _para_specific(units(k), terms) and not is_specific(units(k)[0].text, terms) and \
                        _best(tscore(k))[1] >= 2 * LEAD_MIN and opens(k) and \
                        any(_CITED_RX.search(u.text) for u in units(k)[:2]):
                    a = i = k
        if lead and not any(_best(tscore(k))[1] >= PARA_MIN for k in (a, a + 1) if k < b and paras[k].kind == "p"):
            return found         # a lead block opens on one of the first two paragraphs, which name no standard
        while i < b:
            # a section's first paragraph may state one rule and apply it before the standard carries on in the next
            # paragraph ("Before entering a default judgment, a court must “look into its jurisdiction ....” Here,
            # subject-matter jurisdiction is premised on ...." / "In determining whether ... courts consider ...")
            part = False
            if i == a and not found and hkind in ("topic", "std") and i + 1 < b and paras[i].kind == "p" and \
                    paras[i + 1].kind == "p" and _para_specific(units(i), terms) and not opens_law(i) and \
                    not _para_specific(units(i + 1), terms):
                us = units(i)
                nt = _best(tscore(i + 1))[0]
                if len(us) >= 2 and not is_specific(us[0].text, terms) and is_specific(us[1].text, terms) and \
                        _CITED_RX.search(us[0].text) and _best(_parent_scores(us[0].text))[1] >= PARA_MIN and \
                        _best(_parent_scores(us[0].text))[0] == nt:
                    cut[i] = (0, 1)
                    part = True
                elif len(us) >= 2 and is_specific(us[0].text, terms):
                    # or the paragraph opens on the motion and then states the law ("While not stated in the Motion,
                    # the Court assumes the Plaintiff brings this Motion under Federal Rule of Civil Procedure 54.
                    # Federal Rule of Civil Procedure 54(b) states, in relevant part: ...")
                    j0 = 1
                    while j0 < len(us) and is_specific(us[j0].text, terms):
                        j0 += 1
                    rest = us[j0:]
                    # (a party's argument may come between the rules: "Step two is satisfied because .... “Ordinarily
                    # ...” .... But D.R. Horton argues .... If the party seeking arbitration argues ...")
                    if rest and j0 <= 2 and 2 * sum(1 for u in rest if is_specific(u.text, terms)) < len(rest) and \
                            not is_specific(rest[-1].text, terms) and _CITED_RX.search(rest[0].text) and \
                            _best(_parent_scores(" ".join(u.text for u in rest)))[1] >= PARA_MIN and \
                            _best(_parent_scores(" ".join(u.text for u in rest)))[0] == nt:
                        cut[i] = (j0, len(us))
                        part = True
            elif i == a and not found and lead and hkind == "issue" and paras[i].kind == "p" and \
                    _para_specific(units(i), terms) and not opens_law(i):
                # a section on one issue whose heading names a standard may open on one sentence of it before the
                # analysis ("Validity and Enforceability of the Arbitration Clause": "The court must decide, first,
                # “whether there is a valid agreement to arbitrate,” .... The Court has determined that ...")
                us = units(i)
                if len(us) >= 2 and not is_specific(us[0].text, terms) and is_specific(us[1].text, terms) and \
                        _CITED_RX.search(us[0].text):
                    t0, s0, _ = _best(_parent_scores(us[0].text))
                    if t0 and s0 >= LEAD_MIN and _parent_scores("", heading).get(t0, 0) > 0:
                        cut[i] = (0, 1)
                        part = True
            # skip paragraphs about the case
            while not part and i < b and (paras[i].kind != "p" or (_para_specific(units(i), terms) and not opens_law(i))):
                if (lead or stop) and (found or i > a or len(units(i)) > (8 if hkind == "issue" else 4)):
                    return found          # a lead block may follow one short opening paragraph about the case
                                          # (under a heading on one issue, the parties' positions on it)
                i += 1
            if i >= b:
                break
            j = i + 1 if part else i
            while j < b and paras[j].kind == "p" and not _para_specific(units(j), terms):
                j += 1
            if j < b and paras[j].kind == "p" and opens_law(j):
                j += 1          # a paragraph that states the law and then applies it closes the run
            elif j < b and j > i and paras[j].kind == "p" and j not in cut and _law_lead(units(j), terms) and \
                    j - 1 not in cut and len(_cut_at_turn(units(j - 1), terms)) == len(units(j - 1)):
                # (only after a paragraph that does not itself turn to the case: a block trims its last paragraph
                # alone, _cut_at_turn)
                cut[j] = (0, 1)     # one sentence of the standard, with its citation, before the case ("Thus, when
                j += 1              # read together, Rules 23(a) and 23(b)(3) establish six requirements .... The
                                    # Court has held that Plaintiffs have established the first four requirements.")
            elif j < b and j > i and paras[j].kind == "p" and _pro_se_close(units(j), terms):
                cut[j] = _pro_se_close(units(j), terms)
                tails.add(j)    # the party's pro se status, then the rule for pro se pleadings, closes the run
                j += 1
            seg = list(range(i, j))
            if lead:
                # a lead block runs while its paragraphs state a standard; one paragraph without a standard's
                # features is kept when the paragraph after it states one again
                keep = []
                head_t = _best(_parent_scores("", heading))[0] if hkind == "topic" and heading else None
                skip: set = set()
                for n, k in enumerate(seg):
                    if k in skip:
                        continue
                    t, s1, _ = _best(tscore(k))
                    if keep and k - keep[-1] == 1:
                        ps = cut.get(k) if k in tails else _pro_se_close(units(k), terms)
                        if ps:
                            # the rule for pro se pleadings closes the standard ("While a pro se litigant’s pleadings
                            # are held to “less stringent standards ...,” ...")
                            keep.append(k)
                            if ps[0]:
                                cut[k] = ps
                                break
                            continue
                    if not keep:
                        if not t or s1 < (PARA_MIN if t == head_t else LEAD_MIN):
                            break
                        if LEAD_OPENS and not opens(k) and not opens_after_case(k) and not (
                                method == "heading" and head_t and tscore(k).get(head_t, 0) >= PARA_MIN):
                            # a lead block opens on the law ("As a general matter, courts have held a plaintiff's
                            # past history of alcohol use may be relevant ..." opens on none); one paragraph of other
                            # law may come first ("Section 1983 ... provides a cause of action" before qualified
                            # immunity)
                            if n == 0 and len(seg) > 1:
                                continue
                            break
                        # under an issue heading ("EMSCO’s Rule 12(b)(1) Motion"), a block opens with the law
                        if (hkind in ("topic", "issue") or k > a) and method == "lead" and \
                                is_specific(units(k)[0].text, terms):
                            # unless one sentence on the case leads into the law ("Both claims are barred by
                            # qualified immunity. “Qualified immunity is a defense available to ...”")
                            us = units(k)
                            if hkind not in ("topic", "issue") or not (
                                    (len(us) >= 3 or (len(us) == 2 and _CITED_RX.search(us[1].text))) and
                                    _best(_parent_scores(us[1].text))[1] >= LEAD_MIN and
                                    not is_specific(us[1].text, terms) and
                                    3 * sum(1 for u in us[1:] if is_specific(u.text, terms)) <= len(us) - 1):
                                # or the paragraph states the law between sentences on the case ("Thus, Willow's
                                # 12(b)(6) motion ... is the proper avenue .... To survive a Rule 12(b)(6) motion ...
                                # Here, ..."): a block of that run of sentences alone
                                run = _law_run(us, terms, LEAD_MIN if hkind in ("topic", "issue") else LEAD_MIN + 2)
                                if run is None:
                                    break
                                cut[k] = run
                                keep.append(k)
                                if run[1] < len(us):
                                    break
                                if run[0] == 0:
                                    del cut[k]
                                continue    # the law runs to the paragraph's end: the next paragraph may carry it on
                    elif not t or s1 < PARA_MIN:
                        # (kept only when neither it nor the next paragraph opens on the case)
                        nk = seg[n + 1] if n + 1 < len(seg) else None
                        t2, s2, _ = _best(tscore(nk)) if nk is not None else (None, 0.0, 0.0)
                        if nk is not None and (not t2 or s2 < PARA_MIN) and n + 2 < len(seg) and k - keep[-1] == 1:
                            # two such paragraphs when the one after them carries on the block's standard
                            # ("Rule 26(a)(2) governs ..." / two paragraphs on disclosure / "If an expert is
                            # properly disclosed, ... Rule 702")
                            nk2 = seg[n + 2]
                            t3, s3, _ = _best(tscore(nk2))
                            if (hkind == "topic" or (hkind == "issue" and not _ISSUE_VERB_RX.search(heading))) and \
                                    t3 and t3 == _best(tscore(keep[0]))[0] and s3 >= PARA_MIN and \
                                    opens(nk2) and \
                                    not is_specific(units(nk2)[0].text, terms) and \
                                    not is_specific(units(k)[0].text, terms) and not is_specific(units(nk)[0].text, terms):
                                keep += [k, nk]
                                skip.add(nk)
                                continue
                        if not (t2 and s2 >= PARA_MIN and (opens(nk) or s2 >= 2 * PARA_MIN) and k - keep[-1] == 1 and
                                (not keep[1:] or _best(tscore(keep[-1]))[1] >= PARA_MIN)) or \
                                is_specific(units(k)[0].text, terms) or is_specific(units(nk)[0].text, terms):
                            break
                    elif is_specific(units(k)[0].text, terms):
                        # a later paragraph that opens on the case has turned to the analysis
                        break
                    keep.append(k)
                seg = keep
                if not seg:
                    return found
            elif stop:
                # in a section that joins the law and the analysis, a paragraph that opens on the case has
                # turned to the analysis
                for n, k in enumerate(seg[1:], 1):
                    if is_specific(units(k)[0].text, terms) and k not in tails:
                        seg = seg[:n]
                        break
            if lead and seg:
                seg = seg + resume(seg, b, heading, hkind)
            found += _segment(seg, heading, hkind, method, parent_topic)
            if lead or (stop and seg and seg[-1] + 1 < j):
                return found
            i = j
        return found

    def resume(seg, b, heading, hkind):
        """The paragraphs of law that carry a lead block's standard on after one or two paragraphs about the case
        (the collateral-order rule, the movant's argument and the Court's reading of it, then "In deciding whether to
        issue a stay of proceedings, the court must consider: “(1) whether the stay applicant ...”"): at most two,
        each opening on the block's standard with its citation and holding no sentence about the case; the next
        paragraph about the case or the next heading stops them."""
        if hkind != "topic":
            return []           # under the analysis's own headings ("DISCUSSION", an issue) the next law is the analysis
        last = seg[-1]
        if last in cut or len(_cut_at_turn(units(last), terms)) < len(units(last)):
            return []           # the block's last paragraph has itself turned to the case
        k, skipped = last + 1, 0
        while k < b and skipped < 2 and paras[k].kind == "p" and k not in cut and \
                _para_specific(units(k), terms) and not opens_law(k):
            k += 1
            skipped += 1
        if not skipped:
            return []
        tops = {_best(tscore(x))[0] for x in seg}
        if hkind == "topic" and heading:
            tops.add(_best(_parent_scores("", heading))[0])
        tops.discard(None)
        out: list = []
        while k < b and len(out) < 2 and paras[k].kind == "p" and k not in cut and opens(k) and \
                not _para_specific(units(k), terms) and any(_CITED_RX.search(u.text) for u in units(k)[:2]):
            t, s1, _ = _best(tscore(k))
            if t not in tops or s1 < PARA_MIN:
                break
            us = units(k)
            if _best(_parent_scores(us[0].text))[1] < LEAD_MIN or not _RULE_OPEN_RX.match(us[0].text):
                break           # its first sentence states the rule and names the standard
            m = 0               # each sentence taken states law with its citation and does not apply it
            while m < len(us) and not is_specific(us[m].text, terms) and _CITED_RX.search(us[m].text) and \
                    not _APPLIES_RX.search(_prose(us[m].text)):
                m += 1
            if m < 2 and m < len(us):
                break
            out.append(k)
            if m < len(us):
                cut[k] = (0, m)     # the paragraph turns to the case ("The third and fourth Nken factors do not
                break               # defeat the stay request in light of the Court's weighing ..."), or a sentence
            k += 1                  # without authority follows: the analysis
        return out

    def _segment(seg, heading, hkind, method, parent_topic):
        """Cut a run of general paragraphs where a second standard begins; one block per standard."""
        if not seg:
            return []
        hsc = _parent_scores("", heading) if hkind == "topic" or (heading and hkind == "std") else {}
        htop, hs1, _ = _best(hsc)
        if hs1 < 9:
            htop = None
        groups = []
        cur_topic = htop or parent_topic
        cur = []
        # a heading that names a subject outside the topics ("Federal Preemption") takes a topic only from the
        # section's opening paragraphs, else it is "other"
        subject = bool(heading) and not htop and hkind != "turn" and not _generic_head(heading)
        for n, k in enumerate(seg):
            sc = pscore(k)
            t, s1, s2 = _best(sc)
            if cur_topic is None and t and s1 >= PARA_MIN and (not subject or n < 2):
                cur_topic = t
            elif not cur and htop and cur_topic == htop and t and t != htop and s1 >= SPLIT_MIN and \
                    t not in ABSORB.get(htop, ()) and sc.get(htop, 0) < 0.5 * s1:
                lsc = _parent_scores(paras[k].text[:220])
                if lsc and lsc.get(t, 0) >= 0.6 * max(lsc.values()):
                    cur_topic = t   # a generic heading ("Defendants' Motion to Dismiss") over a first paragraph on
                                    # another standard (Rule 12(b)(1)): the paragraph names its standard
            elif t and cur_topic and t != cur_topic and s1 >= SPLIT_MIN and \
                    (t not in ABSORB.get(cur_topic, ()) or (t in _ABSORB_NAMED.get(cur_topic, ()) and sc.get(cur_topic, 0) == 0) or
                     (t in _ABSORB_FULL.get(cur_topic, ()) and s1 >= FULL_MIN and sc.get(cur_topic, 0) < 0.2 * s1 and
                      sum(pscore(x).get(cur_topic, 0) for x in cur) >= PARA_MIN)) and \
                    sc.get(cur_topic, 0) < 0.5 * s1 and cur:
                lead_txt = paras[k].text[:220]
                lsc = _parent_scores(lead_txt)
                if lsc.get(t, 0) >= 0.6 * max(lsc.values()) if lsc else False:
                    groups.append((cur_topic, cur))
                    cur = []
                    cur_topic = t
            cur.append(k)
        if cur:
            groups.append((cur_topic, cur))
        # the substantive law that follows a standard in the same section (the McDonnell Douglas framework after the
        # summary-judgment standard; the elements of an ADA claim after Rule 12(b)(6)) is not part of the standard:
        # a closing run of paragraphs that barely name it, two of them not at all
        gi = 0
        while gi < len(groups):
            gt, ks = groups[gi]
            if gt and gt != "other" and len(ks) >= 3:
                rel = (gt,) + tuple(ABSORB.get(gt, ())) + tuple(FAMILY.get(gt, ()))
                ps = [max(pscore(k).get(r, 0.0) for r in rel) for k in ks]
                for c in range(1, len(ks) - 1):
                    top = max(ps[:c])
                    # (one such paragraph when it opens on the law of the claim, "In an asbestos exposure case under
                    # Louisiana law, the claimant must demonstrate ...")
                    if top >= SPLIT_MIN and all(v < 0.2 * top for v in ps[c:]) and ps[c] == 0 and \
                            (sum(1 for v in ps[c:] if v == 0) >= 2 or _CLAIM_LAW_RX.match(paras[ks[c]].text)):
                        groups[gi:gi + 1] = [(gt, ks[:c]), ("other", ks[c:])]
                        gi += 1
                        break
            gi += 1
        # a paragraph on unopposed motions (Local Rule 7.5) opens the standard that follows it, whatever rule it
        # borrows ("a motion such as one for summary judgment cannot be granted simply because there is no opposition")
        for gi in range(len(groups) - 2, -1, -1):
            if all(_UNOPPOSED_RX.search(paras[k].text[:250]) for k in groups[gi][1]):
                groups[gi + 1] = (groups[gi + 1][0], groups[gi][1] + groups[gi + 1][1])
                del groups[gi]
        # one paragraph of a related standard beside another ("Federal courts are courts of limited jurisdiction"
        # before the removal standard) belongs to that standard
        gi = 0
        while gi + 1 < len(groups):
            (t1, k1), (t2, k2) = groups[gi], groups[gi + 1]
            if t1 and t2 and t2 in FAMILY.get(t1, ()) and (len(k1) == 1 or len(k2) == 1):
                groups[gi:gi + 2] = [(t2 if len(k1) == 1 else t1, k1 + k2)]
                continue
            gi += 1
        out = []
        single = sum(1 for g in groups if g[0] != "other") <= 1
        for gi, (gt, ks) in enumerate(groups):
            sc = _joined_scores([x for k in ks for x in pparts(k)], heading if gi == 0 else "")
            t, s1, s2 = _best(sc)
            if gt == "other":
                if hkind != "std":
                    continue
                t = "other"
            elif htop and gi == 0 and gt and gt != htop and gt not in ABSORB.get(htop, ()) and \
                    gt not in FAMILY.get(htop, ()):
                t = gt          # a generic motion heading over a section that opens on its own standard (above)
            elif htop and gi == 0 and htop in _HEAD_YIELDS and _yields(htop, ks):
                t = _HEAD_YIELDS[htop]   # "Motion in Limine to Exclude Laughery" over the Rule 702 standard
            elif htop and gi == 0 and (sc.get(htop, 0) >= 0.5 * s1 or s1 < SPLIT_MIN):
                t = htop        # the heading names the standard, unless the text plainly states another
            elif htop and gi == 0:
                pass
            elif subject and gi == 0 and gt and gt != parent_topic and sc.get(gt, 0) < LEAD_MIN:
                t, s1 = None, 0.0   # a section on a subject ("Interpretation of Insurance Contracts") whose text
                                    # barely names a standard ("... resolved on summary judgment")
            elif gt and (sc.get(gt, 0) >= (0.4 if gt == parent_topic else 0.7) * s1 or
                         (gt == parent_topic and s1 < PARA_MIN)):
                t = gt          # a stray feature ("service of subpoenas" in a cite) does not override the section's topic
            elif subject and gi == 0 and not gt:
                t, s1 = None, 0.0
            if t and t == parent_topic == gt or t == "other":
                pass             # a sub-section of its parent's standard ("a. Timeliness" under intervention)
            elif not t or s1 < PARA_MIN:
                if hkind == "std" and s1 >= 0:
                    t = "other"
                else:
                    continue
            margin = (s1 - s2) / s1 if s1 else 0.0
            base = {"heading": 0.9, "lead": 0.75, "split": 0.8}[method if single else "split"]
            if htop:
                base = 0.95
            conf = round(min(0.99, base * (0.7 + 0.3 * margin)), 2)
            ups = [units(k)[cut[k][0]:cut[k][1]] if k in cut else units(k) for k in ks]
            ups[0] = _trim_lead(ups[0], terms)
            ups[-1] = _cut_at_turn(ups[-1], terms)
            if opens_law(ks[-1]):
                ups[-1] = _general_prefix(ups[-1], terms) or ups[-1]
            out.append(Block(topic=t, heading=heading, paras=ups, start=ks[0], end=ks[-1] + 1,
                             method=method if single else "split", conf=conf))
        # a paragraph that turns from one standard to a second ("... Rule 12(b)(1) jurisdictional attack first.
        # Personal jurisdiction is ...") is cut at the turn; its second part opens the second standard's block
        res = []
        for bi, b in enumerate(out):
            head = _lead_turn(b, terms)
            if head is not None:
                # the block's first paragraph opens on a second standard and turns to the block's own ("Federal
                # Rules of Civil Procedure 12(b)(1) and 12(b)(6) provide ... Under Rule 12(b)(6), dismissal is
                # appropriate ..."): the opening joins the block before it on that standard, or stands as its own
                t0, first = head
                if res and res[-1].topic == t0 and res[-1].end == b.start:
                    pb = res[-1]
                    res[-1] = Block(topic=t0, heading=pb.heading, paras=pb.paras + [first], start=pb.start,
                                    end=b.start + 1, method=pb.method, conf=pb.conf)
                else:
                    res.append(Block(topic=t0, heading=b.heading, paras=[first], start=b.start, end=b.start + 1,
                                     method=b.method, conf=round(b.conf * 0.9, 2)))
                b = Block(topic=b.topic, heading=b.heading, paras=[b.paras[0][len(first):]] + b.paras[1:],
                          start=b.start, end=b.end, method=b.method, conf=b.conf)
            j = _unit_turn(b.paras[-1], b.topic, terms)
            if j is None:
                res.append(b)
                continue
            rest = b.paras[-1][j:]
            t2 = _best(_parent_scores(" ".join(u.text for u in rest)))[0]
            pre = b.paras[:-1] + [b.paras[-1][:j]]
            pre_units = [u for pu in pre for u in pu]
            # the part before the turn stays a block unless it is about the case ("Petitioner objects to the
            # recommendation ... The Court must conduct a de novo review ...")
            if 2 * sum(1 for u in pre_units if is_specific(u.text, terms)) <= len(pre_units):
                res.append(Block(topic=b.topic, heading=b.heading, paras=pre, start=b.start, end=b.end,
                                 method="split", conf=b.conf))
            elif _absorbed(b.topic, t2):
                # a turn to a standard commonly stated with this one does not take the paragraph from its first
                # standard when what comes before the turn is mostly about the case
                res.append(b)
                continue
            nb = out[bi + 1] if bi + 1 < len(out) else None
            if nb is not None and nb.topic == t2 and nb.start == b.end:
                out[bi + 1] = Block(topic=t2, heading=nb.heading, paras=[rest] + nb.paras, start=b.end - 1, end=nb.end,
                                    method="split", conf=nb.conf)
            else:
                res.append(Block(topic=t2, heading=heading if not res else b.heading, paras=[rest], start=b.end - 1,
                                 end=b.end, method="split", conf=round(b.conf * 0.9, 2)))
        return res

    def _yields(htop, ks):
        """Does the text under a heading on a motion in limine state the Rule 702 standard rather than its own?"""
        other = _HEAD_YIELDS[htop]
        tx = _joined_scores([x for k in ks for x in pparts(k)])
        return tx.get(other, 0) >= SPLIT_MIN and tx.get(other, 0) >= 2 * tx.get(htop, 0)

    def do_std(h, depth=0, analysis=False):
        """A heading that names a standard: one block per sub-heading, or the section split by paragraph. Under a
        heading that joins the law and the analysis ("APPLICABLE LAW AND ANALYSIS"), a sub-section on one of the
        case's issues gives a block only where it opens on the law."""
        end = section_end(h)
        kids = child_heads(h, end)
        head = paras[h].text
        lead_here = analysis and kinds[h] == "issue"
        if not kids:
            res = run_blocks(h + 1, end, head, kinds[h], "heading", stop=lead_here)
            if kinds[h] == "std" and _squash(head).startswith(("APPLICABLELAW", "GOVERNINGLAW", "RELEVANTLAW")):
                res = [b for b in res if b.topic != "other"]
            return res, end
        res = []
        first = kids[0]
        if first > h + 1:
            res += run_blocks(h + 1, first, head, kinds[h], "heading", stop=lead_here)
        sub_lvl = min(paras[j].level for j in kids)
        tops = [j for j in kids if paras[j].level == sub_lvl]
        combined = analysis or bool(_COMBINED_HEAD_RX.search(head))
        for n, j in enumerate(tops):
            jend = tops[n + 1] if n + 1 < len(tops) else end
            k = kinds[j]
            if k in ("turn", "end", "bg"):
                break
            inner = child_heads(j, jend)
            if inner and depth < 3:
                sub, _ = do_std(j, depth + 1, combined)
                res += sub
            else:
                # a sub-heading that names no topic ("a. Timeliness") states part of its parent's standard
                res += run_blocks(j + 1, jend, paras[j].text, "topic" if k == "topic" else "std", "heading",
                                  _inherit(ancestor_topic(j, 6)) if depth else None, stop=combined and k == "issue")
        return res, end

    i = 0
    n = len(paras)
    std_ids: set = set()      # blocks found under a heading that names a standard ("LEGAL STANDARD")
    while i < n:
        p = paras[i]
        if p.kind != "h":
            i += 1
            continue
        k = kinds[i]
        if k == "std":
            res, end = do_std(i)
            std_ids.update(id(b) for b in res)
            blocks += res
            i = max(i + 1, end) if not res else end
            continue
        if k == "topic":
            end = section_end(i)
            kids = child_heads(i, end)
            stop = kids[0] if kids else end
            res = run_blocks(i + 1, stop, p.text, "topic", "heading" if _names_standard(p.text, terms) else "lead",
                             lead=True)
            # under a heading that names the motion ("Motion to Dismiss Pursuant to Rule 12(b)(1)"), a related
            # standard is that motion's ("Amount in Controversy" states 12(b)(1) jurisdiction, not removal)
            anc = ancestor_topic(i)
            for blk in res:
                if anc and blk.topic != anc and blk.topic in FAMILY.get(anc, ()):
                    blk.topic = anc
            blocks += res
            i += 1
            continue
        if k == "turn":
            end = section_end(i)
            kids = child_heads(i, end)
            stop = kids[0] if kids else end
            res = run_blocks(i + 1, stop, p.text, "turn", "lead", lead=True)
            if not res and kids and stop == kids[0] and kinds[stop] == "issue":
                # "III. LAW & ANALYSIS" / "A. Preliminary Pre-filing Injunctions": the first sub-section may state
                # the standard under a heading that names no rule
                sub_end = section_end(stop)
                inner = child_heads(stop, sub_end)
                res = run_blocks(stop + 1, inner[0] if inner else sub_end, paras[stop].text, "issue", "lead", lead=True)
            blocks += res
            i += 1
            continue
        if k == "issue" and ISSUE_LEADS and not under_bg(i):
            # a section on one of the case's issues ("a. Individual Capacity") may open on a standard that the
            # topics name ("Qualified immunity is a defense available to government officials ..."); a part of the
            # background ("I. Background" / "A. The Complaint") does not
            end = section_end(i)
            kids = child_heads(i, end)
            stop = kids[0] if kids else end
            res = run_blocks(i + 1, stop, p.text, "issue", "lead", lead=True)
            blocks += [b for b in res if b.topic != "other" and b.conf >= 0.6]
            i += 1
            continue
        i += 1
    # a ruling without headings: the leading paragraphs that state a standard
    if not heads:
        blocks += run_blocks(0, n, "", "none", "lead", lead=True) if False else _no_head_blocks(paras, units, tscore, terms, _segment)
    # a standard stated under its own heading is the ruling's statement of it; the opening of the analysis that
    # states the same standard again ("DISCUSSION": "Diversity jurisdiction exists where ... Here, ...") is not
    # unless its own heading names that standard's subject and it cites its own authorities ("ii. Standing" under a
    # heading-named Rule 12(b)(1) standard)
    headed: dict = {}
    for b in blocks:
        if id(b) in std_ids:
            headed.setdefault(b.topic, set()).update(_cite_keys(b))
    blocks = [b for b in blocks if not (b.method == "lead" and b.topic in headed and b.heading and
                                        _heading_kind(b.heading) in ("turn", "issue") and
                                        (not _parent_scores("", b.heading).get(b.topic) or
                                         _FINDING_HEAD_RX.match(b.heading.strip()) or
                                         _restates(_cite_keys(b), headed[b.topic])))]
    # one block per paragraph range
    seen: set = set()
    out = []
    for b in sorted(blocks, key=lambda b: b.start):
        if sum(len(u.text.split()) for pu in b.paras for u in pu) < 8:
            continue           # a stray line ("2nd", the day written in by hand under the signature)
        if not any(_CITED_RX.search(u.text) for pu in b.paras for u in pu):
            continue           # a statement of a standard cites its authority; a run of prose that cites none is not one
        if b.start in seen:
            # the second part of a paragraph cut where it turns to a second standard shares that paragraph
            part = (out and b.start == out[-1].end - 1 and b.paras and b.paras[0] and out[-1].paras and
                    b.paras[0][0].text not in {u.text for u in out[-1].paras[-1]})
            if not part:
                continue
        seen.update(range(b.start, b.end))
        out.append(b)
    _removal_jurisdiction(out)
    _ruling_context(out, terms)
    for b in out:
        b.topic = _refiled(b, terms)
        # a block of a broader standard that states a narrower one split from it (Rule 59(e) from reconsideration)
        if b.topic in SPLIT_OF:
            b.topic = _split_topic(b)
        b.paras = [_mark_quotes(pu) for pu in b.paras]
    return out


# A block quotation that the text runs into its paragraph after a colon ("Federal Rule of Evidence 702, which
# provides: A witness who is qualified ...", "As the Fifth Circuit has held: When a defendant removes ..."): a verb of
# saying or "as follows", then the quotation, which opens on a capital, a bracket, a parenthesis, or a number. Not a
# list the court writes itself ("A claim for negligence ... requires: (1) a duty", "the notice must state: i. ...").
_BLOCK_INTRO_RX = re.compile(
    r"(?<!must )(?<!shall )(?<!should )(?<!may )\b(?:provides|provided|provide|states|stated|state|reads|read|says|said|"
    r"instructs|instructed|explains|explained|directs|directed|holds|held|observed|noted|reasoned|cautioned|"
    r"emphasized|announced|declared|as\s+follows|in\s+(?:relevant|pertinent)\s+part)"
    r"(?:,?\s+in\s+(?:relevant\s+|pertinent\s+)?part,?)?(?:,?\s+that)?\s*:(?:\s+(?=[A-Z(\[\d])|\s*$)")


def _mark_quotes(units: list) -> list:
    """A paragraph's units with each block quotation that the text runs in after its colon set in quotation marks
    (its own double quotation marks made single) and the units it spans joined into one, marked block=True. The
    quotation runs to the citation sentence that follows it ("... to the facts of the case.” Fed. R. Evid. 702.") or
    to the paragraph's end, and stops before a later sentence that quotes in its own quotation marks, the court's own
    words resuming ("Fifth Circuit authority clarifies: Dismissal with prejudice is only permissible where there is
    “a clear record of delay ...”"). A colon inside a quotation the unit already opened introduces nothing, and a
    passage of fewer than 50 words whose first sentence quotes in its own marks is the court's sentence ("The
    Circuit explained: Section 3 of the Federal Arbitration Act “compels [a] court to stay the proceeding” ...")."""
    out: list = []
    i, n = 0, len(units)
    while i < n:
        u = units[i]
        m = next((mm for mm in _BLOCK_INTRO_RX.finditer(u.text)
                  if u.text.count("“", 0, mm.start()) <= u.text.count("”", 0, mm.start())), None)
        got = _quote_span(units, i, m.end()) if m else None
        if got is None and u.qstart > 0 and u.text.count("“", 0, u.qstart) <= u.text.count("”", 0, u.qstart):
            got = _quote_span(units, i, u.qstart)   # indented, after the court's colon (Para.quotes)
        if got is None and ":" in u.text:
            got = _colon_quote(units, i)
        if got is None:
            out.append(u)
            i += 1
            continue
        k, text = got
        out.append(Unit(text=text, page=u.page, notes=tuple(nn for x in units[i:k + 1] for nn in x.notes), block=True))
        i = k + 1
    return out


# a colon that ends the court's sentence before a quotation set off by indentation alone, its first sentence opening
# on a capital ("... none of which are given dispositive weight: The private interest factors are: (1) ...")
_COLON_BLOCK_RX = re.compile(r"(?<=[a-z]):\s+(?=[A-Z][a-z]+\s)")
_CASE_CITE_RX = re.compile(r"\sv\.\s|\bIn\s+re\s|\d\s(?:U\.\s?S\.|S\.\s?Ct\.|F\.\s?(?:2d|3d|4th|Supp)|So\.\s?[23]d|WL)\s")
_IN_RE_END_RX = re.compile(r"\bIn\s+re$")


def _colon_quote(units: list, i: int):
    """_quote_span for a block quotation after a colon that no verb of saying introduces: taken only when the passage
    holds no quotation marks of its own, runs to at least 30 words, and ends at a citation of a case
    ("... (4) the application of foreign law. In re Volkswagen, 545 F.3d 304, 315 (5th Cir. 2008)."); else None."""
    t = units[i].text
    lead = sentences(t)[0] if t.strip() else ""
    at = t.find(lead) if lead else -1
    lead_end = at + len(lead) if at >= 0 else len(t)
    for m in _COLON_BLOCK_RX.finditer(t):
        if m.start() >= lead_end or _CASE_CITE_RX.search(t[:m.start() + 1]) or _IN_RE_END_RX.search(t, 0, m.start()):
            continue            # a colon in a citation ("In re: Vioxx", "Federal Practice & Procedure: Civil § 1368")
        if t.count("“", 0, m.start()) > t.count("”", 0, m.start()):
            continue
        got = _quote_span(units, i, m.end())
        if got is None:
            return None
        k, text = got
        close = text.rfind("”")
        tail = text[close + 1:].strip()
        merged = " ".join(x.text for x in units[i:k + 1])
        passage = merged[m.end(): m.end() + close - m.end() - 1]
        first_tail = sentences(tail)[0] if tail else ""
        if "“" in passage or "”" in passage or len(passage.split()) < 30 or not first_tail or \
                cite_kind(first_tail) != "auth" or "“" in first_tail or not _CASE_CITE_RX.search(first_tail):
            return None
        return got
    return None


def _quote_span(units: list, i: int, q0: int):
    """(the last unit, the joined text with the quotation marked) for a block quotation opening at units[i].text[q0:],
    or None (see _mark_quotes)."""
    first = None                      # the quotation's first sentence
    k, cut = i, None                  # the last unit, and where in its text the quotation ends
    while k < len(units):
        t = units[k].text
        pos = q0 if k == i else 0
        sents = sentences(t[pos:]) if pos < len(t) else []
        if not sents:
            k += 1
            continue
        if first is not None and ("“" in sents[0] or "”" in sents[0]):
            k -= 1                    # the court's own sentence: the quotation ended with the unit before
            cut = len(units[k].text)
            break
        if first is None:
            first = sents[0]
        for sent in sents[1:]:
            if cite_kind(sent):
                at = t.find(sent, pos)
                cut = at if at >= 0 else len(t)
                break
        if cut is not None:
            break
        k += 1
    if first is None:
        return None
    k = min(k, len(units) - 1)
    if cut is None:
        cut = len(units[k].text)
    merged = " ".join(x.text for x in units[i:k + 1])
    end = len(merged) - len(units[k].text) + cut
    quote, tail = merged[q0:end].rstrip(), merged[end:].lstrip()
    el = _ELLIPSIS_TURN_RX.search(quote)
    if el and ("“" in quote[el.end():] or "”" in quote[el.end():]):
        # the court's own sentence after an ellipsis that ends the quotation ("... no just reason for delay. … Thus,
        # to certify ... the court must determine that “there is no just reason for delay.”")
        quote, tail = quote[:el.end()].rstrip(), (quote[el.end():] + " " + tail).strip()
    tc = _TAIL_CITE_RX.search(quote)
    if tc and tc.start() > 0:
        # a citation run into the quotation's last sentence ("... to certain matters Fed. R. Civ. P. 26(c)(1).")
        quote, tail = quote[:tc.start()].rstrip(), (quote[tc.start():].strip() + " " + tail).strip()
    if not quote or ("“" in first or "”" in first) and len(quote.split()) < 50:
        return None
    return k, merged[:q0] + "“" + quote.replace("“", "‘").replace("”", "’") + "”" + (" " + tail if tail else "")


# a rule's or statute's citation at the end of a sentence with no period between ("... matters Fed. R. Civ. P. 26(c)(1).")
_ELLIPSIS_TURN_RX = re.compile(r"(?:…|\.\s\.\s\.)\.?(?=\s+[A-Z])")
_TAIL_CITE_RX = re.compile(r"(?<=[a-z,;.…])(?<!\bin)(?<!\bof)(?<!\bto)(?<!\bby)(?<!\bunder)(?<!\bwith)(?<!\bsee)(?<!\band)(?<!\bor)"
                           r"(?<!\bthe)\s+(?:Fed\.\s?R\.\s?(?:Civ|Evid|App|Crim|Bankr)\.\s?(?:P(?:roc)?\.\s?)?|"
                           r"FED\.\s?R\.\s?(?:CIV|EVID)\.\s?(?:P\.\s?)?|\d{1,2}\s+U\.\s?S\.\s?C\.(?:\s?A\.)?\s+§+\s?)"
                           r"\d[\w.()\-–]{0,30}\.?$")


# A screening order's standard (28 U.S.C. §§ 1915(e)(2) and 1915A, 42 U.S.C. § 1997e(c)): the court reads the
# complaint of a plaintiff proceeding in forma pauperis or a prisoner on its own motion, for frivolousness as well as
# for failure to state a claim. The section restates the Rule 12(b)(6) standard; it is not a ruling on a motion.
_SCREEN_RX = re.compile(r"§+\s?1915\s?(?:\(e\)|A\b)|\b1915A\b|\b1915\s?\(e\)|in\s+forma\s+pauperis|\bIFP\b|frivolous|"
                        r"arguable\s+basis|(?-i:Neitzke)|(?-i:Denton v\. Hernandez)|1997e\s?\(c\)|sua\s+sponte|malicious", re.I)
# What a Rule 702 standard names: the rules on opinion testimony, Daubert and its sequels, the gatekeeping role,
# reliability. Rule 26(a)(2)'s own words ("evidence under Federal Rule of Evidence 702, 703, or 705") do not count.
_EXPERT_LAW_RX = re.compile(r"\b(?:rules?|evid(?:ence|\.)|FRE)\s+70[1-6]\b(?!,\s?703,?\s+(?:or|and)\s+705)|(?-i:Daubert)|"
                            r"(?-i:Kumho)|(?-i:Joiner)|gatekeep|\breliab|ipse\s+dixit", re.I)


# What a Rule 12(b)(1) motion's own standard names (the rule, the three bases a court may rest on, the attacks).
_R12B1_MOTION_RX = re.compile(r"12\s?\(b\)\s?\(1\)|\brule\s+12\b|the\s+complaint\s+alone|(?-i:Ramming)|(?-i:Williamson v\. Tucker)|"
                              r"(?-i:Home Builders Ass)|(?-i:Paterson v\. Weinberger)|fac(?:ial|tual)\s+attack|(?-i:Menchaca)|"
                              r"(?-i:Barrera-Montenegro)", re.I)


def _removal_jurisdiction(out: list) -> None:
    """A ruling on removal states the jurisdiction the removal rests on (federal question, diversity, the amount in
    controversy): those sections are the removal standard, unless the ruling also decides a Rule 12(b)(1) motion."""
    if not any(b.topic == "remand" for b in out):
        return
    juris = [b for b in out if b.topic == "r12b1"]
    if any(_R12B1_MOTION_RX.search(b.heading) or any(_R12B1_MOTION_RX.search(u.text) for pu in b.paras for u in pu)
           for b in juris):
        return
    for b in juris:
        b.topic = "remand"


def _screening_para(pu: list) -> bool:
    hits = sum(1 for u in pu if _SCREEN_RX.search(u.text))
    return hits >= min(2, len(pu)) and 2 * hits >= len(pu)


# A Rule 12 standard a ruling states on no motion of its own: the pleading standard of a screening order (28 U.S.C.
# § 1915(e)(2)), and the jurisdiction a court examines before it enters a default judgment.
_R12B6_MOTION_RX = re.compile(r"12\s?\(\s?b\s?\)\s?\(\s?6\s?\)|\b12\s?\(\s?c\s?\)|motions?\s+to\s+dismiss|"
                              r"motions?\s+for\s+judgment\s+on\s+the\s+pleadings", re.I)


def _screening_block(b) -> bool:
    units = [u for pu in b.paras for u in pu]
    hits = sum(1 for u in units if _SCREEN_RX.search(u.text))
    return hits >= 3 and 2 * hits >= len(units)


def _ruling_context(out: list, terms) -> None:
    """Blocks a ruling's other blocks show to state no motion's standard: a screening order's pleading standard
    ("Pleading Standard" after "Statutorily-Mandated Review") and a default judgment's examination of jurisdiction
    ("Subject Matter Jurisdiction" after the Rule 55 standard), unless the block names a Rule 12 motion."""
    if any(_screening_block(b) for b in out):
        for b in out:
            if b.topic in ("r12b6", "r12c") and not _screening_block(b) and not _R12B6_MOTION_RX.search(b.heading) and \
                    not any(_R12B6_MOTION_RX.search(u.text) for pu in b.paras for u in pu):
                b.topic = "other"
    if any(b.topic == "default" for b in out):
        for b in out:
            if b.topic == "r12b1" and not _R12B1_MOTION_RX.search(b.heading) and \
                    not any(_R12B1_MOTION_RX.search(u.text) for pu in b.paras for u in pu):
                b.topic = "other"


# A block read as the preliminary-injunction standard that states another injunction's: a permanent injunction
# (actual success on the merits) or an injunction against a vexatious litigant's filings (the All Writs Act).
_OTHER_INJUNCTION_RX = re.compile(r"permanent\s+injunct|actual\s+success\s+on\s+the\s+merits|pre-?filing\s+injunct|"
                                  r"vexatious(?:\s+and\s+\w+)?\s+litigants?|all\s+writs\s+act|(?-i:Baum v\. Blue Moon)|"
                                  r"\b1651\b", re.I)
_PRELIM_RX = re.compile(r"preliminary\s+injunct|temporary\s+restraining|(?-i:\bTRO\b)|likelihood\s+of\s+success|"
                        r"likely\s+to\s+succeed", re.I)
# Where a Rule 702 block turns to the rules on expert disclosures ("Meanwhile, Federal Rule of Civil Procedure 26
# governs the disclosure obligations applicable to expert testimony."), the disclosure rules are no part of it.
_DISCLOSURE_RX = re.compile(r"\b26\s?\(\s?a\s?\)\s?\(\s?2\s?\)|\brule\s+26\b[^.;]{0,80}?\bdisclos|disclosure\s+obligations|"
                            r"expert\s+disclosures?|non-?retained\s+experts?|\b37\s?\(\s?c\s?\)", re.I)


def _cut_disclosure(b, terms) -> bool:
    """Cut a Rule 702 block where it turns to the rules on expert disclosures, when the sentences before the turn
    state the rule on expert testimony. True when the block was cut."""
    flat = [(pi, k, u) for pi, pu in enumerate(b.paras) for k, u in enumerate(pu)]
    for j in range(1, len(flat)):
        u = flat[j][2]
        if not _DISCLOSURE_RX.search(u.text) or _EXPERT_LAW_RX.search(u.text):
            continue
        general = [x for _, _, x in flat[:j] if not is_specific(x.text, terms)]
        hits = sum(1 for x in general if _EXPERT_LAW_RX.search(x.text))
        if not general or not hits or 4 * hits < len(general):
            return False
        pi, k = flat[j][0], flat[j][1]
        whole = len(b.paras) == b.end - b.start
        keep = b.paras[:pi] + ([b.paras[pi][:k]] if k else [])
        if whole:
            b.end = b.start + len(keep)
        b.paras = keep
        return True
    return False


def _refiled(b, terms) -> str:
    """The topic of a finished block, or "other" where the sections around it misread it: a screening order's
    standard read as Rule 12 (most of its sentences name screening), a block read as Rule 702 whose general
    sentences do not state the rule on expert testimony (deadlines for Daubert motions in a scheduling order, the
    rules on expert disclosures; a block that states the rule and then turns to the disclosures is cut there), a
    block read as the preliminary-injunction standard that states a permanent or a pre-filing injunction's, and a
    block under a heading on conversion to summary judgment that states the Rule 12 standard (that standard), and
    a block read as Rule 41(b) that opens on Rule 37(b) and states it in a third of its sentences (Rule 37(b)). A
    block found at the head of a section on one of the case's issues whose heading does not name its standard, and
    whose sentences after the first name it once at most, states another subject's law ("While an underlying
    compensation order is on appeal ... regardless of any appeal or motion to reconsider")."""
    units = [u for pu in b.paras for u in pu]
    if b.method == "lead" and b.heading and units and _heading_kind(b.heading) == "issue":
        keys = {b.topic} | FAMILY.get(b.topic, set())
        if not any(_parent_scores("", b.heading).get(k, 0) for k in keys):
            named = [n for n, u in enumerate(units) if any(_parent_scores(u.text).get(k, 0) for k in keys)]
            if len(named) <= 1 and (not named or named[0] > 0):
                return "other"
    if b.topic in ("r12b6", "r12b1", "r12c"):
        hits = sum(1 for u in units if _SCREEN_RX.search(u.text))
        if hits >= 3 and 2 * hits >= len(units):
            return "other"
        # a Rule 12(b)(6) section that opens or closes with the screening standard keeps its Rule 12 paragraphs
        whole = len(b.paras) == b.end - b.start
        while len(b.paras) > 1 and _screening_para(b.paras[0]):
            b.paras = b.paras[1:]
            b.start += whole
        while len(b.paras) > 1 and _screening_para(b.paras[-1]):
            b.paras = b.paras[:-1]
            b.end -= whole
    elif b.topic == "daubert":
        general = [u for u in units if not is_specific(u.text, terms)]
        hits = sum(1 for u in general if _EXPERT_LAW_RX.search(u.text))
        if not general or hits <= 1 and 4 * hits < len(general):
            return b.topic if _cut_disclosure(b, terms) else "other"
    elif b.topic == "injunction":
        other = sum(1 for u in units if _OTHER_INJUNCTION_RX.search(u.text))
        prelim = sum(1 for u in units if _PRELIM_RX.search(u.text) and not _OTHER_INJUNCTION_RX.search(u.text))
        if other > prelim:
            return "other"
    elif b.topic == "r41b" and units:
        # a section that opens on Rule 37(b) and joins Rule 41(b) to it ("Under Federal Rules of Civil Procedure 37,
        # if a party 'fails to obey an order to provide or permit discovery,' ... The Rules also provide that ...
        # Fed. R. Civ. Proc. 41(b).") states the sanction for disobeying a discovery order
        lean = [_split_weights(u.text, "r37b", "sanctions")[0] - _parent_scores(u.text).get("r41b", 0) for u in units]
        on = sum(1 for v in lean if v > 0)
        if lean[0] > 0 and on >= 3 and 3 * on >= len(units):
            return "r37b"
    elif b.topic == "r56" and b.heading and _CONVERT_HEAD_RX.search(b.heading):
        # "Conversion to Summary Judgment" over the Rule 12(c) or 12(b)(6) standard and Rule 12(d): the text names
        # the Rule 12 motion more than summary judgment
        sc = _joined_scores([u.text for u in units])
        t, s1, _ = _best({k: v for k, v in sc.items() if k in ("r12b6", "r12c")})
        if t and s1 > sc.get("r56", 0):
            return t
    return b.topic


_CONVERT_HEAD_RX = re.compile(r"(?i)\bconver(?:t|ts|ted|ting|sion)\b")


_DECREE_START_RX = re.compile(r"(?:(?:Accordingly|Therefore|Thus|Considering\s+the\s+foregoing|[Ff]or\s+(?:the|these)\s+(?:foregoing\s+)?"
                              r"reasons(?:\s+(?:stated|set\s+forth)\s+(?:above|herein))?)[,;]?\s+){0,2}IT\s+IS\s+(?:HEREBY\s+|FURTHER\s+)?"
                              r"(?:ORDERED|RECOMMENDED)\b")


def _no_head_blocks(paras, units, pscore, terms, segment):
    """A ruling without headings: runs of general paragraphs that open with a standard."""
    out = []
    i = 0
    n = len(paras)
    while i < n:
        if _DECREE_START_RX.match(paras[i].text):
            break              # what follows the decree is the order's close ("A motion for reconsideration ... must be filed")
        sc = pscore(i)
        t, s1, _ = _best(sc)
        if t and s1 >= LEAD_MIN + 2 and not _para_specific(units(i), terms) and units(i) and \
                not is_specific(units(i)[0].text, terms):
            j = i + 1
            while j < n and not _para_specific(units(j), terms):
                t2, s2, _ = _best(pscore(j))
                if not t2 or s2 < PARA_MIN:
                    break
                j += 1
            if j < n and _para_specific(units(j), terms) and _general_prefix(units(j), terms):
                j += 1      # the law stated at the head of a paragraph that applies it
            out += segment(list(range(i, j)), "", "none", "lead", None)
            i = j
        elif t and s1 >= LEAD_MIN + 2 and units(i) and _para_specific(units(i), terms) and \
                _general_prefix(units(i), terms) and \
                _best(_parent_scores(" ".join(u.text for u in _general_prefix(units(i), terms))))[1] >= LEAD_MIN + 2:
            out += segment([i], "", "none", "lead", None)
            i += 1
        else:
            i += 1
    return out


# ------------------------------------------------------------------------------------------------ CLI


def _resolve(arg: str) -> Path:
    p = Path(arg)
    if p.exists():
        return p
    if "|" in arg:
        case, doc = arg.split("|", 1)
        return TEXTS / f"{case.replace(':', '_')}_{doc}.txt"
    return p


def _title_for(path: Path) -> str:
    m = re.match(r"^(\d)_(\d\d-[a-z]{2}-\d{5})_(\w+)\.txt$", path.name)
    if not m:
        return ""
    case, doc = f"{m.group(1)}:{m.group(2)}", m.group(3)
    try:
        with open(ROOT / "data" / "opinions.json", encoding="utf-8") as f:
            for line in f:
                if f'"case":"{case}"' in line and f'"doc":"{doc}"' in line:
                    return json.loads(line.strip().rstrip(",")).get("title", "")
    except OSError:
        pass
    return ""


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__.strip().splitlines()[-1])
        return 2
    for a in args:
        path = _resolve(a)
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"{a}: {e}")
            continue
        doc = read_doc(raw)
        title = _title_for(path)
        blocks = standard_blocks(doc, title)
        print(f"== {path.name}  {title}  ({doc.pages} pages, {len(doc.paras)} paragraphs, {len(doc.footnotes)} footnotes)")
        if not blocks:
            print("   no standard block")
        for b in blocks:
            pages = sorted({u.page for para in b.paras for u in para})
            span = f"{pages[0]}" if len(pages) == 1 else f"{pages[0]}-{pages[-1]}"
            print(f"-- {b.topic}  [{b.method} {b.conf:.2f}]  \"{b.heading}\"  pages {span}  paras {b.start}-{b.end - 1}")
            for k, para in enumerate(b.paras):
                for u in para:
                    nt = f" [fn {','.join(map(str, u.notes))}]" if u.notes else ""
                    print(f"   {k}.{u.page:>3}  {u.text}{nt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
