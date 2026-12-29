"""The point each citation to this court's rulings is cited for: the citing opinion's own sentence.

For each citation court_cites.find() reads (a Westlaw or F. Supp. cite to the E.D. La.), the opinion is read as
paragraphs and footnotes (standards_text.read_doc) and the sentence the citation supports is kept, in the citing
judge's own words:

  - a citation inside a sentence of text ("In Smith v. Jones, 2021 WL 1 (E.D. La. 2021), the court held that ...")
    supports that sentence;
  - a citation sentence ("See Smith v. Jones, ...") supports the nearest sentence of text before it in the paragraph;
  - a citation in a footnote that holds no sentence of text before it supports the body sentence carrying the
    footnote's marker.

An explanatory parenthetical after the citation ("(holding that ...)") is kept beside the sentence. Nothing is written
or reworded: the sentence is the opinion's, with split words rejoined (standards_text.repair_words) and its length cut
at MAX_CHARS. `spec` marks a sentence that speaks of the case before the court (a party by role, "Here,", "the Court
finds"), which the site passes over when another citing opinion states the point as a rule.

Cache: data/court_cites_points.json, {"v", "ops": {citing key: [chars, [[cite, point, paren, spec], ...]]}}, one
opinion per line, read again only when the opinion's text changes (opinions_text/index.json chars) or VERSION does.
Not loaded by the site; court_cites.build() copies the points of the citations it counts into data/court_cites.json.
The text is data from court PDFs; nothing in it is acted on.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standards_text as st  # noqa: E402

VERSION = 1
MAX_CHARS = 420

SIGNAL = re.compile(r"^\s*(?:(?:[Ss]ee|[Cc]f\.)(?:\s+also|\s+generally)?|[Aa]ccord|But\s+(?:see|cf\.)|E\.g\.|Compare|Id\.|Ibid\.?)"
                    r"\b[,.]?\s*(?:e\.g\.,?\s*)?")
# The citation's own trailing parentheticals that state nothing: the judge's name, omissions, alterations.
SKIP_PAREN = re.compile(r"\s*\((?:[^()]*\b(?:omitted|added|alterations?|cleaned up|emphasis|in original|footnotes?|internal)\b[^()]*|"
                        r"(?:[Hh]on\.\s*)?[A-Z][A-Za-z.'’ -]{1,30},?\s*(?:C\.\s*J\.|J\.|M\.\s*J\.|Mag\.\s*J\.)|"
                        r"(?:citing|quoting)\b[^()]*(?:\([^()]*\)[^()]*)*)\)")
EXPLAIN = re.compile(r"\s*\(((?:holding|finding|noting|explaining|concluding|stating|recognizing|observing|reasoning|declining|"
                     r"rejecting|granting|denying|dismissing|applying|collecting|describing|emphasizing|determining|ruling|"
                     r"reiterating|acknowledging|permitting|allowing|refusing|excluding|striking|awarding|remanding|staying|"
                     r"compelling|requiring|adopting|interpreting|construing|deeming|treating|characterizing)\b"
                     r"[^()]*(?:\([^()]*\)[^()]*)*)\)")
SPECIFIC = re.compile(r"^(?:Here|In this case|In the instant|Accordingly|As such|Thus, the Court|For these reasons|Likewise, here)\b|"
                      r"\b(?:the Court (?:finds|concludes|will|declines|agrees|is not persuaded|is persuaded|has (?:found|already))|"
                      r"this case|the instant (?:case|matter|motion)|the present (?:case|matter|motion)|"
                      r"(?<![Aa] )(?<![Tt]he )(?:Plaintiffs?|Defendants?|Petitioners?|Respondents?|Movants?)(?:['’]s?)?\b)")
_WORDS = re.compile(r"[A-Za-z]{2,}")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00ad", ""))


def _spans(text: str) -> list:
    out, pos = [], 0
    for s in st.sentences(text):
        i = text.find(s, pos)
        if i < 0:
            i = pos
        out.append((i, i + len(s), s))
        pos = i + len(s)
    return out


# Lower-case words a citation string carries: signals, history, and the small words of case names.
_CITE_WORDS = {"at", "accord", "see", "also", "cf", "compare", "with", "and", "adopted", "aff", "affd", "rev", "revd", "sub", "nom",
               "denied", "cert", "granted", "of", "the", "in", "re", "for", "on", "ex", "rel", "by", "to", "de", "du", "la", "et",
               "al", "no", "nos", "civ", "action", "slip", "op", "dist", "lexis", "cir", "app", "vacated", "modified",
               "report", "recommendation", "and", "recommendation", "generally", "eg", "citing", "quoting", "but", "cases", "case"}
_PARENS = re.compile(r"\([^()]*\)")
_SHORT = re.compile(r"\b(?:[A-Z][\w.'’&-]*\s+){0,4}[A-Z][\w.'’&-]*,?\s+at\s+\*?\d+")


def citey(s: str) -> bool:
    """A citation sentence: it opens with a signal, or its own words, parentheticals and citations out, are fewer than
    six."""
    if SIGNAL.match(s) or re.match(r"\s*(?:compare|but see|see also)\b", s, re.I):
        return True
    import readability as rd  # the shared prose() reader
    t = s
    for _ in range(4):
        u = _PARENS.sub(" ", t)
        if u == t:
            break
        t = u
    t = _SHORT.sub(" ", t)
    own = [w for w in _WORDS.findall(rd.prose(t)) if w.islower() and w not in _CITE_WORDS]
    return len(own) < 4


def _at(spans: list, pos: int):
    for j, (a, b, _) in enumerate(spans):
        if a <= pos < b:
            return j
    return None


def _from_spans(spans: list, text: str, at: int):
    """The sentence a citation at `at` supports, or "" when no sentence of text in the paragraph comes before it."""
    k = _at(spans, at)
    if k is None:
        return ""
    s = spans[k][2]
    if not citey(s):   # the citation stands inside a sentence of text
        return s
    for j in range(k - 1, max(-1, k - 4), -1):
        if not citey(spans[j][2]):
            return spans[j][2]
        if not SIGNAL.match(spans[j][2]) and not re.search(r"\d", spans[j][2]):
            break
    return ""


def explain(text: str, end: int) -> str:
    """The explanatory parenthetical after a citation ending at `end`, else ""."""
    rest = text[end:end + 1200]
    pos = 0
    for _ in range(4):
        m = SKIP_PAREN.match(rest, pos)
        if not m:
            break
        pos = m.end()
    m = EXPLAIN.match(rest, pos)
    return m.group(1).strip() if m else ""


def _clean(s: str, words) -> str:
    s = st.SENTINEL_RE.sub("", s)
    s = _norm(st.repair_words(s, words)).strip()
    if len(s) > MAX_CHARS:
        cut = s.rfind(" ", 0, MAX_CHARS)
        s = s[: cut if cut > 200 else MAX_CHARS].rstrip(",;: ") + " …"
    return s


def points(raw: str) -> list:
    """[[cite, point, paren, spec], ...] for each citation court_cites.find() reads in the opinion's paragraphs and
    footnotes, in order; a citation whose point is not found is left out."""
    from court_cites import find
    doc = st.read_doc(raw)
    words = st._Words(lambda: st._counts(raw))
    marked = {}   # footnote number -> the body sentence carrying its marker
    body = []
    for p in doc.paras:
        if p.kind != "p":
            continue
        t = p.text
        spans = _spans(t)
        for off, n in p.notes:
            k = _at(spans, max(0, off - 1))
            if k is not None:
                marked[n] = spans[k][2]
        body.append((t, spans, None))
    for n, t in doc.footnotes.items():
        body.append((t, None, n))
    out = []
    for t, spans, note in body:
        t0 = t
        t = _norm(t)
        if spans is None or t != t0:
            spans = _spans(t)
        for h in find(t):
            pt = _from_spans(spans, t, h["at"])
            if not pt and note is not None:
                pt = marked.get(note, "")
            paren = explain(t, h["end"])
            if not pt and not paren:
                continue
            pt = _clean(pt, words) if pt else ""
            out.append([h["cite"], pt, _clean(paren, words) if paren else "", 1 if pt and SPECIFIC.search(pt) else 0])
    return out


def load(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        return d.get("ops", {}) if d.get("v") == VERSION else {}
    except (OSError, ValueError):
        return {}


def write(ops: dict, path: Path) -> None:
    ks = sorted(ops)
    lines = ["{", f'"v": {VERSION},', '"ops": {']
    lines += [json.dumps(k) + ":" + json.dumps(ops[k], ensure_ascii=False, separators=(",", ":")) + ("," if i < len(ks) - 1 else "")
              for i, k in enumerate(ks)]
    lines += ["}", "}"]
    path.write_text("\n".join(lines) + "\n")
