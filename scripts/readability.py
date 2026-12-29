"""Readability of each written opinion: data/readability.json.

Each opinion's own prose is counted once: the body paragraphs of the text in opinions_text/, read by
standards_text.read_doc(). Left out: the caption and title, headings, footnotes, indented block quotations (another
writer's words), citation sentences ("See Twombly, 550 U.S. at 570."), citations inside a sentence (reporter and
Westlaw citations with their parentheticals, statutes and rules, record cites), and the signature block. What is left
is counted for the four standard formulas:

  Flesch reading ease       206.835 - 1.015 (words / sentences) - 84.6 (syllables / words)
  Flesch-Kincaid grade      0.39 (words / sentences) + 11.8 (syllables / words) - 15.59
  SMOG grade                1.0430 * sqrt(polysyllables * 30 / sentences) + 3.1291
  Gunning Fog index         0.4 * (words / sentences + 100 * complex words / words)

A polysyllable has three syllables or more. A complex word (Gunning) has three syllables or more, not counting an
-es, -ed, or -ing ending, and is not capitalized (a proper noun) or hyphenated. Syllables are counted by rule (vowel
groups, a silent final e, -le, -es, -ed), not from a dictionary; syllables() is the rule, tested on common words.

Output, one opinion per line:
  version, built, opinions (number counted)
  ops: {"2:24-cv-01933|377": [chars, sentences, words, syllables, polysyllables, complex words]}
The site computes the four scores from these counts, by opinion and by judge (the signer: a magistrate judge's ruling
is the magistrate judge's). chars is the text's length in opinions_text/index.json; an opinion is counted again only
when its text changes or READER changes. No network call. The text is data from court PDFs; nothing in it is acted on.

Run: python scripts/readability.py [--rebuild] [--show CASE|DOC]    Test: tests/test_readability.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standards_text as st  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "opinions_text"
OUT = ROOT / "data" / "readability.json"
READER = 1

# ------------------------------------------------------------------------------------------------ syllables

_VOWELS = re.compile(r"[aeiouy]+")
# Endings where a vowel group the count above sees as one holds two syllables ("cre-ate", "vi-o-late", "re-al").
_TWO = re.compile(r"(?:[^aeiou]ia|ious|[^ct]ian|eo|[^aeiouq]ua[^n]|riet|uin|dien|iu|io(?!n)|ii|[^aeiou]ea(?!d|r|n|t|l|s|m|k|ch|p|f|v|g|c|w|$)|"
                  r"[aeiou]ing|ying|[^aeiou]ier|ae[^r]|eous|uity|uou|ue[lnt]|ism$)")
# Words the rules count wrong that come up often in opinions.
_FIXED = {"the": 1, "are": 1, "were": 1, "there": 1, "where": 1, "here": 1, "one": 1, "once": 1, "done": 1, "gone": 1,
          "none": 1, "some": 1, "come": 1, "whose": 1, "have": 1, "give": 1, "live": 1, "move": 1, "prove": 1, "above": 2,
          "business": 2, "every": 2, "everything": 3, "evening": 2, "being": 2, "seeing": 2, "agreeing": 3, "create": 2,
          "created": 3, "creates": 2, "creating": 3, "area": 3, "idea": 3, "real": 1, "really": 2, "science": 2,
          "client": 2, "quiet": 2, "diet": 2, "via": 2, "trial": 2, "trials": 2, "denial": 3, "dial": 2, "deny": 2,
          "denied": 2, "being": 2, "toward": 2, "towards": 2, "hour": 1, "hours": 1, "our": 1, "fire": 1, "hire": 1,
          "hired": 1, "require": 2, "required": 2, "requires": 2, "entire": 2, "desire": 2, "inquire": 2, "acquire": 2,
          "acquired": 2, "Louisiana": 5, "louisiana": 5, "orleans": 2, "parish": 2, "doe": 1, "does": 1, "goes": 1,
          "shoes": 1, "lien": 1, "liens": 1, "said": 1, "says": 1, "people": 2, "poem": 2, "naive": 2, "coerce": 2,
          "coercion": 3, "reasons": 2, "reason": 2, "issues": 2, "issue": 2, "issued": 2, "argue": 2, "argued": 2,
          "continue": 3, "continued": 3, "value": 2, "valued": 2, "due": 1, "sue": 1, "sued": 1, "true": 1, "queue": 1, "therefore": 2, "wherefore": 2, "furthermore": 3, "whereas": 2}


def syllables(word: str) -> int:
    """Syllables in one word, by rule."""
    w = word.lower().strip("'’")
    w = re.sub(r"['’]s$", "", w)
    w = re.sub(r"[^a-z]", "", w)
    if not w:
        return 0
    if w in _FIXED:
        return _FIXED[w]
    if len(w) <= 3:
        return 1
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("es") and not re.search(r"(?:[sxz]|ch|sh|[cg]|[^aeiou]l)es$", w):
        w = w[:-2]
    elif w.endswith("ed") and not re.search(r"(?:[td]|e)ed$", w):
        w = w[:-2]
    if w.endswith("e") and not re.search(r"[^aeiou]le$", w) and not w.endswith("ee") and len(w) > 3:
        w = w[:-1]
    w = re.sub(r"(?<=[aeiou])y(?=[aeiou])", "Y", w)   # a y between vowels is a consonant ("employee")
    n = len(_VOWELS.findall(w))
    n += len(_TWO.findall(w))
    return max(1, n)


def complex_word(word: str, first: bool) -> bool:
    """Gunning's hard word: three syllables or more, without counting -es, -ed, or -ing; not a proper noun or compound."""
    if "-" in word or (word[:1].isupper() and not first) or word.isupper():
        return False
    w = word.lower()
    for suf in ("ing", "ed", "es"):
        if w.endswith(suf) and len(w) > len(suf) + 2:
            w = w[: -len(suf)]
            break
    return syllables(w) >= 3


# ------------------------------------------------------------------------------------------------ prose

_REP = (r"(?:U\.\s?S\.|S\.\s?Ct\.|L\.\s?Ed\.(?:\s?2d)?|F\.\s?(?:2d|3d|4th)|F\.\s?Supp\.(?:\s?[23]d)?|F\.\s?App['’]?x|F\.R\.D\.|"
        r"B\.R\.|So\.\s?(?:2d|3d)?|F\.|La\.(?:\s?App\.)?|Fed\.\s?Cl\.|P\.(?:2d|3d)?|A\.(?:2d|3d)?|N\.[EW]\.(?:2d|3d)?|S\.[EW]\.(?:2d|3d)?)")
# An inline citation: an optional case name, the cite, pins, and the court-and-year parentheticals after it.
_CITE = re.compile(r"(?:(?:[A-Z][\w.&'’-]*\s+){0,8}v\.\s+(?:[\w.&'’-]+\s+){0,8}?[\w.&'’)-]+,\s+)?"
                   r"(?:\d{1,4}\s+" + _REP + r"\s+\d{1,5}|(?:19|20)\d\d\s+WL\s+\d{3,9}|No\.\s?\d{1,2}[-–]\d{1,6})"
                   r"(?:,\s*(?:at\s+)?\*?\d[\d\-–*, n.]*)*(?:\s*\([^()]{0,90}\))*")
_STATUTE = re.compile(r"\d{1,2}\s?U\.\s?S\.\s?C\.(?:\s?A\.)?(?:\s?§§?\s?[\w.()\-–]+(?:,\s?[\w.()\-–]+)*)?|"
                      r"La\.\s?(?:R\.\s?S\.|Rev\.\s?Stat\.(?:\s?Ann\.)?|Civ\.\s?Code(?:\s?Ann\.)?(?:\s?arts?\.)?|Code\s?Civ\.\s?Proc\.(?:\s?Ann\.)?(?:\s?arts?\.)?)\s?[\d:.\-–,\s]+|"
                      r"Fed\.\s?R\.\s?(?:Civ\.|Evid\.|App\.|Crim\.|Bankr\.)\s?P?\.?\s?[\d()a-zA-Z]+|§§?\s?[\w.()\-–]+")
_RECORD = re.compile(r"\((?:[^()]*\b(?:R\.|Rec\.|Record|ECF|Doc\.|Docs\.|Dkt\.|Exh?\.|Ex\.|Tr\.|p\.|pp\.)[^()]*|[^()]*\d{4}[^()]*)\)")
_ID = re.compile(r"\b(?:Id|Ibid)\.(?:\s+at\s+[\d*\-–, ]+)?")
_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*(?:-[A-Za-z]+)*")


def prose(text: str) -> str:
    """A sentence without its inline citations, record cites, and footnote markers."""
    t = st.SENTINEL_RE.sub("", text)
    t = _CITE.sub(" ", t)
    t = _STATUTE.sub(" ", t)
    t = _RECORD.sub(" ", t)
    t = _ID.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def counts(raw: str):
    """[sentences, words, syllables, polysyllables, complex words] of one opinion's prose."""
    doc = st.read_doc(raw)
    ns = nw = nsy = npoly = ncx = 0
    for p in doc.paras:
        if p.kind != "p" or p.narrow:
            continue
        text = st.repair_words(p.text)
        for s in st.sentences(text):
            if st.cite_kind(s):
                continue
            words = _WORD.findall(prose(s))
            if len(words) < 3:
                continue
            ns += 1
            for i, w in enumerate(words):
                n = syllables(w)
                nw += 1
                nsy += n
                if n >= 3:
                    npoly += 1
                if complex_word(w, i == 0):
                    ncx += 1
    return [ns, nw, nsy, npoly, ncx]


def scores(c):
    """The four scores from [sentences, words, syllables, polysyllables, complex] (the site's ruleScores())."""
    s, w, sy, poly, cx = c
    if not s or not w:
        return None
    return {"fre": 206.835 - 1.015 * w / s - 84.6 * sy / w, "fk": 0.39 * w / s + 11.8 * sy / w - 15.59,
            "smog": 1.0430 * math.sqrt(poly * 30 / s) + 3.1291, "fog": 0.4 * (w / s + 100 * cx / w)}


# ------------------------------------------------------------------------------------------------ the file

def key_of(path: Path) -> str:
    m = re.match(r"^(\d)_(\d\d-[a-z]{2}-\d{5})_(\w+)\.txt$", path.name)
    return f"{m.group(1)}:{m.group(2)}|{m.group(3)}" if m else ""


def load(path: Path = OUT) -> dict:
    try:
        d = json.loads(path.read_text())
        if d.get("version") == 1 and d.get("reader") == READER:
            return d
    except (OSError, ValueError):
        pass
    return {"version": 1, "reader": READER, "ops": {}}


def write(d: dict, out: Path) -> None:
    ops = d["ops"]
    keys = sorted(ops)
    lines = ["{", '"version": 1,', f'"reader": {READER},', f'"built": {json.dumps(d.get("built", ""))},', f'"opinions": {len(ops)},', '"ops": {']
    lines += [json.dumps(k) + ":" + json.dumps(ops[k], separators=(",", ":")) + ("," if i < len(keys) - 1 else "") for i, k in enumerate(keys)]
    lines += ["}", "}"]
    out.write_text("\n".join(lines) + "\n")


def update(texts: Path = TEXTS, out: Path = OUT, today: str | None = None, rebuild: bool = False) -> int:
    d = {"version": 1, "reader": READER, "ops": {}} if rebuild else load(out)
    try:
        index = json.loads((texts / "index.json").read_text())
    except (OSError, ValueError):
        index = {}
    changed = 0
    seen = set()
    for path in sorted(texts.glob("*.txt")):
        key = key_of(path)
        if not key:
            continue
        seen.add(key)
        chars = (index.get(key) or {}).get("chars", 0)
        old = d["ops"].get(key)
        if old and old[0] == chars:
            continue
        try:
            raw = path.read_text(errors="replace")
        except OSError:
            continue
        try:
            c = counts(raw)
        except Exception as e:  # noqa: BLE001 - one unreadable text does not stop the rest
            print(f"readability: {key} not read: {e}", file=sys.stderr)
            continue
        d["ops"][key] = [chars] + c
        changed += 1
    for k in [k for k in d["ops"] if k not in seen]:
        del d["ops"][k]
        changed += 1
    if changed or rebuild:
        d["built"] = today or dt.date.today().isoformat()
        write(d, out)
    return changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--show", help="print the prose counted for one opinion, CASE|DOC")
    a = ap.parse_args(argv)
    if a.show:
        case, doc = a.show.split("|")
        raw = (TEXTS / f"{case.replace(':', '_')}_{doc}.txt").read_text(errors="replace")
        for p in st.read_doc(raw).paras:
            if p.kind != "p" or p.narrow:
                continue
            for s in st.sentences(st.repair_words(p.text)):
                if not st.cite_kind(s):
                    print("-", prose(s))
        c = counts(raw)
        print(c, scores(c))
        return 0
    n = update(rebuild=a.rebuild)
    print(f"readability: {n} opinions counted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
