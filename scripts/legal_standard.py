#!/usr/bin/env python3
"""The Legal Standard drafter: data/standards/index.json and data/standards/<CODE>.json.

Each district judge recites the standard for each kind of motion in a "Legal Standard" section that repeats, nearly
word for word, across the judge's written rulings. For every judge and every standard this script:

  1. finds the standard sections ("blocks") in the judge's own written rulings (scripts/standards_text.py; reports and
     recommendations and rulings a magistrate judge signed are left out);
  2. cuts each block into units, a sentence with the citation sentences that support it, and reads each unit's
     citations (scripts/standards_cite.py: short forms and Id. resolved against the ruling's own full citations);
  3. groups near-identical units across the judge's rulings on the standard (`cluster()`); a group's support is the
     number of the judge's rulings that contain the sentence;
  4. groups the judge's rulings into versions of the section (rulings whose recurring sentences overlap; often one law
     clerk's template) and takes the version of the judge's newest ruling (`Standard`); drafts the sentences that stand
     in half or more of that version's newest rulings (two per docket at most; copies of one section in related cases
     count once), in the judge's order and paragraphs, each in the wording the judge uses now (newer rulings weigh
     more; a wording with words of its own case gives way to a general one); leaves out by rule a sentence that names a
     party, speaks of "here" or "this case", calls a party by its role, speaks in the first person, or states a
     finding (`usable()`); quotes Rule 702 as amended Dec. 1, 2023 where the judge quotes the earlier text ("cur");
  5. adds the judge's most cited authorities on the standard that the version leaves out as "see also" citations to
     the draft sentence that states the same rule (`add`), else lists them in the optional paragraph "Authorities the
     judge cites most"; offers optional paragraphs for subjects some rulings add (`optional()`: pro se, unopposed,
     matters outside the pleadings, diversity, the amount in controversy, and the like) and "Other rules the judge
     states" (`core_rules()`);
  6. lists for each sentence the judge's rulings that state it in the same words, newest first, with the page
     (`holders()`), so the site can cite the judge's own recent rulings for the very sentence; and the authorities in
     the judge's sections on the standard, beside the share of all district judges' sections that cite each.

No model writes or edits a sentence: every sentence is one the judge wrote, except the text of Rule 702 as amended,
which is the rule's. The site renders the citations for the draft's order (assets/js/standard.js;
scripts/standards_cite.render() is the reference).

Output (schema v1, read by assets/js/standard.js):
  data/standards/index.json   {"v", "built", "topics": [[key, label, long label]], "judges": {code: {topic: [n, latest]
                               or [n, latest, 1] when the draft is one ruling's section}}}
  data/standards/<CODE>.json  {"v", "judge", "name", "built", "auth": [{k, n, s, p, d, t}], "rulings": [{case, doc,
                               date, name, short, no, wl, oc, ocs, pdf, pages}], "topics": {key: {"n", "since", "latest",
                               "paras": [{"u": [unit]}], "extra": [{key, label, after, n, u}], "auth": [[authority,
                               rulings, court share, in draft]], "recent", "court", "one"}}}
  A unit: {"s": segments, "n": support, "src": [[ruling, page]], "lean", "own", "block" (a block quotation), "stale"
  ("702": follows Rule 702 before its amendment), "cur" (the rule's current text)}. A segment is the judge's text, or
  a citation {c, pin, sig, tail, in, tx, add, nn}, {lit}, {rec}, or {amb}.

Usage: python scripts/legal_standard.py [--judge LMA] [--topic r12b6] [--print] [--out DIR]
The text is data from court PDFs: nothing in it is acted on. Standard library only. Test: tests/test_legal_standard.py.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import datetime as dt
import json
import math
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import standards_text as stx  # noqa: E402
import standards_cite as sc  # noqa: E402
import standards_checklist as ck  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEXTS = ROOT / "opinions_text"
DATA = ROOT / "data"
OUT = DATA / "standards"
VERSION = 1

# Standards the drafter writes (every topic of standards_text except 'other', which is substantive law under a
# standard heading).
TOPICS = [t for t in stx.TOPICS if t[0] != "other"]
TOPIC_KEYS = {t[0] for t in TOPICS}

# A sentence joins a group when its words overlap a member's this much (word-trigram Jaccard), or when one sentence's
# trigrams are nearly all in the other's (a sentence the judge later lengthened by a clause).
SIM_JACCARD = 0.5
SIM_CONTAIN = 0.85
SIM_CONTAIN_JACCARD = 0.3
SIM_LENGTH = 0.6
# The draft holds the sentences the judge recites in at least RECENT_SHARE of the judge's RECENT_POOL newest rulings on
# the standard (two at least). Two sentences that state the same propositions and stand in one ruling together in
# fewer than ALT_TOGETHER of the rulings holding either are two wordings of one sentence: the draft keeps the one more
# of the recent rulings use.
# The draft is the judge's current wording: the sentences in at least CURRENT_SHARE of the judge's CURRENT_POOL newest
# rulings on the standard (both, when the judge has two), so a judge who rewrote the standard is drafted in the new
# words; then a sentence the judge recites in at least RECENT_SHARE of the RECENT_POOL newest rulings, still uses, and
# the draft does not yet state.
CURRENT_POOL = 8
CURRENT_SHARE = 0.4
RECENT_POOL = 20
RECENT_SHARE = 0.5
ALT_TOGETHER = 0.25
# The judge's versions of a section (a chambers template, often one law clerk's): rulings whose recurring sentences
# match a version's core by TEMPLATE_DICE (Dice's coefficient) are one version. The draft follows the version most of
# the newest dockets use, when it stands in TEMPLATE_MIN rulings or more; a sentence joins the draft when it stands in
# TEMPLATE_SHARE of that version's current rulings.
TEMPLATE_DICE = 0.6
TEMPLATE_MIN = 3
TEMPLATE_SHARE = 0.5
# Copies: rulings of one day whose sections share COPY_DICE of their sentences (Dice's coefficient) count once; so do
# rulings of one family of related cases (FAMILY_MIN dockets or more on the standard against the same party, such as
# the Deepwater Horizon B3 cases against BP Exploration & Production), whatever the day.
COPY_DICE = 0.9
FAMILY_MIN = 3
# The current version's rulings the draft counts: one per docket, the newest CURRENT_POOL, within CURRENT_YEARS of the
# newest; a sentence must also stand in one of the NEWEST_HOLD newest of them. In ordering, a current ruling's pair
# orders count CURRENT_WEIGHT times another ruling's.
CURRENT_YEARS = 3
NEWEST_HOLD = 3
CURRENT_WEIGHT = 3
# A version (FILL_MIN rulings or more) that stands in fewer than three dockets counts a docket's second newest ruling
# too (PER_DOCKET rulings of a docket at most), up to three rulings: one docket's run of rulings in one version is still
# the judge's current wording (Judge Barbier's seven Daubert rulings in one docket). Without a version, one a docket.
PER_DOCKET = 2
FILL_MIN = 2
# With a current pool of SMALL_POOL rulings or fewer, a sentence of the newest current ruling that the judge recites in
# another ruling too joins the draft.
SMALL_POOL = 3
# Two wordings that the checklist cannot tell apart stand in one place of the judge's section: between the same
# sentences (SLOT_SHARED content words in common at least and SLOT_BOTH of them, Jaccard), or after or before the same
# sentence with SLOT_ONE of their content words in common. Each falls short of the draft alone; together they are the
# judge's current sentence ("The qualified immunity doctrine tries to balance two competing societal interests" and
# "The qualified immunity defense 'balances two important interests'", each between the doctrine's definition and the
# two-prong test).
SLOT_SHARED = 3
SLOT_BOTH = 0.15
SLOT_ONE = 0.3
# The wording vote: each ruling's vote weighs WORDING_DECAY times the vote of the ruling just newer than it, so the
# judge's newest rulings outvote older ones (two newest agreeing outweigh any number of older rulings); wordings within
# WORDING_TIE of the most votes tie.
WORDING_DECAY = 0.7
WORDING_TIE = 0.1
# Paragraph breaks: when the NEWEST_BREAKS newest current rulings holding two sentences one after the other agree on a
# break between them (or on none), they decide.
NEWEST_BREAKS = 3
# Two wordings of one sentence share ALT_WORDS of their content words (Jaccard); an optional sentence sharing DUP_WORDS
# with a draft sentence repeats it. A ruling holds a wording when its sentence's word trigrams match by HOLD_JACCARD.
ALT_WORDS = 0.3
DUP_WORDS = 0.6
# Two wordings that cite one authority at one page, without a proposition of the checklist in common, are one sentence
# when they share ALT_PIN_WORDS of their content words.
ALT_PIN_WORDS = 0.4
PIN_PAGE_RE = re.compile(r"(?:at )?\*?(\d+)")
HOLD_JACCARD = 0.7
# A ruling of the standard's HOLD_TEXT_POOL newest whose section does not state a draft sentence holds it too when its
# text states it word for word elsewhere (a sentence the reader left outside the section), HOLD_TEXT_MIN letters and
# digits at least, citing one of the sentence's authorities within HOLD_CITE_AFTER letters and digits after it.
HOLD_TEXT_POOL = 25
HOLD_TEXT_MIN = 30
HOLD_CITE_AFTER = 1500
# A "see also" comes from another wording of the very sentence: like length (SEE_LENGTH) and words (SEE_JACCARD).
SEE_LENGTH = 0.7
SEE_JACCARD = 0.5
# With no version, the draft is one of the FALLBACK_POOL newest sections.
FALLBACK_POOL = 3
# An optional paragraph's lead sentence stands in EXTRA_SHARE of the judge's rulings on the standard, two at least.
EXTRA_SHARE = 0.04
# A rule of the checklist (standards_checklist.py) that the judge's sentences state in CORE_SHARE of the judge's recent
# rulings on the standard, two at least, and that neither the draft nor an optional paragraph states, is offered in the
# optional paragraph "Other rules the judge states": the judge's recurring sentence for it, CORE_MAX at most.
CORE_SHARE = 1 / 3
CORE_MAX = 6
# Authorities: the judge's TOP_AUTH most cited on the standard, each cited in at least TOP_AUTH_SHARE of the
# judge's sections, are in the draft: a "see also" citation on the draft sentence that states the rule the judge cites
# the authority for (the same proposition of the checklist, SEE_PROPS of the propositions of the two sentences and
# SEE_WORDS of their words, at most SEE_MAX added to one sentence; the page most of the judge's rulings give it there,
# with its subsequent history), else the judge's sentence in the optional paragraph (MOST_MAX sentences).
TOP_AUTH = 8
TOP_AUTH_SHARE = 0.3
SEE_PROPS = 0.5
SEE_WORDS = 0.01
SEE_MAX = 2
MOST_MAX = 5
AUTH_LIST = 30
# Each sentence lists at most SRC_MAX of the judge's rulings that hold it; each standard lists RECENT_MAX rulings.
SRC_MAX = 8
RECENT_MAX = 25
# The drafter cites one of the judge's rulings after the first sentence of each paragraph, at most OWN_MAX times.
OWN_MAX = 3
MIN_RECUR = 2           # a draft with fewer sentences the judge states in two rulings or more is one ruling's section ("one")

WORD_RE = re.compile(r"[a-z0-9]+")
TRIGRAM = 3


# ------------------------------------------------------------------------------------------------ inputs

def load_rows(path=DATA / "opinions.json"):
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip().rstrip(",")
        if line.startswith("{"):
            rows.append(json.loads(line))
    return rows


def own_rulings(rows, judges, magistrates):
    """The district judges' own written rulings: not a report and recommendation, not signed by a magistrate judge
    (data/magistrates.json `opinions`), on or after the judge's first day on the bench."""
    mj = {(r.get("case"), str(r.get("doc"))) for r in (magistrates.get("opinions") or [])}
    start = {j["code"]: j.get("bench_start") or "2000-01-01" for j in judges}
    out = []
    for r in rows:
        if r.get("judge") not in start or int(r.get("rr") or 0):
            continue
        if (r.get("case"), str(r.get("doc"))) in mj or (r.get("date") or "") < start[r["judge"]]:
            continue
        out.append(r)
    return out


def text_path(row):
    return TEXTS / (row["case"].replace(":", "_") + "_" + str(row["doc"]) + ".txt")


def outcomes_by_ruling(path=DATA / "outcomes.json"):
    try:
        rows = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {(r.get("case"), str(r.get("doc"))): r for r in rows if isinstance(r, dict)}


# ------------------------------------------------------------------------------------------------ reading a ruling

def prop_text(segs):
    """A unit's own words: its literal text without the citations."""
    return "".join(s for s in segs if isinstance(s, str))


def subject_text(segs):
    """A unit's words for matching an optional subject (EXTRA_SUBJECTS): its literal text with the statutes and rules
    it names in its text ("in order to remove under 28 U.S.C. § 1442"), without its citations."""
    return "".join(s if isinstance(s, str) else (s.get("lit") or "") if isinstance(s, dict) and s.get("in") else ""
                   for s in segs)


def shingles(text):
    w = WORD_RE.findall(text.lower())
    if len(w) < TRIGRAM:
        return frozenset([" ".join(w)]) if w else frozenset()
    return frozenset(" ".join(w[i:i + TRIGRAM]) for i in range(len(w) - TRIGRAM + 1))


def _walk(segs):
    for s in segs:
        if isinstance(s, dict):
            yield s
            for tl in s.get("tail") or []:
                if isinstance(tl, dict):
                    yield from _walk(tl.get("c") or [])
                    yield from _walk(tl.get("x") or [])
            if "x" in s:
                yield from _walk(s["x"])


def seg_flags(segs):
    """(keys cited, a record citation present, an unresolved citation present)."""
    keys, rec, amb = [], False, False
    for s in _walk(segs):
        if "rec" in s:
            rec = True
        elif "c" in s:
            if s.get("c"):
                keys.append(s["c"])
            else:
                amb = True
    return keys, rec, amb


def read_ruling(row):
    """The standard blocks of one ruling: [{"topic", "heading", "units": [unit dicts]}]. A unit: text, page, para
    (its paragraph within the block), segs (citation segments), keys, rec, amb, specific, sh (trigram set)."""
    try:
        raw = text_path(row).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    doc = stx.read_doc(raw)
    title = row.get("title") or ""
    blocks = stx.standard_blocks(doc, title)
    blocks = [b for b in blocks if b.topic in TOPIC_KEYS]
    if not blocks:
        return []
    terms = stx.case_terms(doc, title)
    table = sc.Table.from_text(raw)
    out = []
    for b in blocks:
        units, prev = [], None
        for pi, para in enumerate(b.paras):
            for u in para:
                segs, prev = sc.tokenize(u.text, table, prev)
                keys, rec, amb = seg_flags(segs)
                text = prop_text(segs)
                units.append({"text": u.text, "page": u.page, "para": pi, "segs": segs, "keys": keys, "rec": rec, "amb": amb,
                              "specific": stx.is_specific(u.text, terms), "sh": shingles(text), "words": len(WORD_RE.findall(text.lower())),
                              "block": bool(getattr(u, "block", False))})
        if units:
            out.append({"topic": b.topic, "heading": b.heading, "units": units, "method": b.method, "caption": list(doc.caption or [])})
    return out


# ------------------------------------------------------------------------------------------------ grouping sentences

def similar(a, b):
    if not a or not b:
        return False
    inter = len(a & b)
    if not inter:
        return False
    j = inter / (len(a) + len(b) - inter)
    if j >= SIM_JACCARD:
        return True
    lo, hi = min(len(a), len(b)), max(len(a), len(b))
    return j >= SIM_CONTAIN_JACCARD and inter / lo >= SIM_CONTAIN and lo >= 4 and lo >= SIM_LENGTH * hi


def cluster(blocks):
    """Groups of near-identical units across blocks. blocks: [{"rid", "date", "units"}], newest first. Each unit gets
    "g", its group's number; returns the groups: {"members": [(block index, unit index)], "rids": set}."""
    groups = []
    index = collections.defaultdict(set)   # trigram -> group numbers
    variants = []                          # group number -> up to four trigram sets of its members
    for bi, b in enumerate(blocks):
        for ui, u in enumerate(b["units"]):
            sh = u["sh"]
            cand = collections.Counter()
            for s in sh:
                for g in index.get(s, ()):
                    cand[g] += 1
            best = None
            for g, _n in sorted(cand.items(), key=lambda kv: (-kv[1], kv[0]))[:6]:
                if any(similar(sh, v) for v in variants[g]):
                    best = g
                    break
            if best is None:
                best = len(groups)
                groups.append({"members": [], "rids": set()})
                variants.append([])
            grp = groups[best]
            grp["members"].append((bi, ui))
            grp["rids"].add(b["rid"])
            u["g"] = best
            if len(variants[best]) < 4 and sh not in variants[best]:
                variants[best].append(sh)
                for s in sh:
                    index[s].add(best)
    return groups


# ------------------------------------------------------------------------------------------------ the draft

QUOTED_RE = re.compile(r"“[^”]{0,2000}”|\"[^\"]{0,2000}\"")
# Words that tie a sentence to the opinion it came from or to the court that wrote it: a back-reference ("as noted
# above"), the first person outside a quotation ("we", "ourselves": a judge borrowing the Fifth Circuit's words).
# "As noted above", "As previously stated,", "as discussed in Part II": not "As noted in Daubert" or a citation's
# subsequent history ("superseded ... on other grounds as noted in Lester"), which cite another court.
BACKREF_RE = re.compile(r"\b(?:as (?:already |previously |earlier )?(?:noted|discussed|explained|stated|set (?:forth|out)|mentioned|described)"
                        r"(?: (?:above|below|earlier|previously|supra|herein)\b|(?=\s*[,;:\u2014])"
                        r"|(?= (?:in|at) (?:Part|Section|note|footnote|n\.|the Court[\u2019']s|this Court[\u2019']s|its (?:prior|previous|earlier)))"
                        r"|(?=\s*$))"
                        r"|(?:discussed|noted|explained|set forth) (?:above|below|supra)|supra (?:Part|Section|note)|infra\b)", re.I)
# The first person anywhere outside a quotation ("We review ...", "Our precedent ...", "Federal courts must satisfy
# ourselves"): a judge borrowing the Fifth Circuit's words without its quotation marks. A quotation of the Fifth
# Circuit's "we" stays (usable() reads the text outside quotation marks; a block quotation is a quotation).
FIRST_PERSON_RE = re.compile(r"(?<![\w\[\]\u2019'-])(?:[Ww]e|[Oo]urs?|[Oo]urselves|us)(?![\w\u2019'-])")
GENDERED_RE = re.compile(r"\b(?:he|she|him|his|her|hers|himself|herself)\b", re.I)
NEUTRAL_RE = re.compile(r"\b(?:his or her|he or she|him or her|her or his)\b", re.I)


# Rule 702 as amended Dec. 1, 2023 ("if the proponent demonstrates to the court that it is more likely than not that
# ... (d) the expert's opinion reflects a reliable application of the principles and methods to the facts of the
# case"). A unit that quotes or restates the rule's earlier text, its preamble ("may testify in the form of an opinion
# or otherwise if:") or its (d) ("the expert has reliably applied the principles and methods"), is superseded where
# the judge's rulings on the standard carry the amended (d): the draft takes the judge's amended wording. Where they
# do not, the unit stays and is marked "stale" for the page to say so.
OLD_702_RE = re.compile(r"(?:has|have)\s+reliably\s+applied\s+(?:the|those)\s+principles\s+and\s+methods"
                        r"|principles\s+and\s+methods\s+(?:employed\s+by\s+the\s+expert\s+)?(?:has|have)\s+been\s+reliably\s+applied"
                        r"|applied\s+the\s+principles\s+and\s+methods\s+reliably|testify\s+thereto\s+in\s+the\s+form"
                        r"|may\s+testify\s+in\s+the\s+form\s+of\s+(?:an\s+)?opinion\s+or\s+otherwise,?\s+if\b(?!\s+the\s+proponent)", re.I)
NEW_702_RE = re.compile(r"reflect(?:s|\[s?\])?\s+a\s+reliable\s+application\s+of\s+the\s+principles", re.I)
AMENDED_702 = "2023-12-01"
# The unit gives the words as the rule's ("Rule 702 provides:", "Federal Rule of Evidence 702 provides that",
# "Pursuant to Federal Rule of Evidence 702, a witness", "The Rule provides:", "The rule permits experts to offer
# opinions if", "A qualified expert witness may testify if “(a)"), not as a court's statement of what a party must
# show ("a “party seeking to introduce expert testimony must show (1) ... (3) the witness has applied the principles
# and methods reliably”", Huss v. Gayden).
RULE_702_SPEAKS_RE = re.compile(
    r"\b(?:Rule|Fed(?:eral|\.)?\s+R(?:ule|\.)?\s+(?:of\s+)?Evid(?:ence|\.)?)\s+702\b(?:\s+of\s+the\s+Federal\s+Rules\s+of\s+Evidence)?"
    r"(?:,\s+which\s+governs\s+[^,:]{1,80},|,\s+which)?\s*(?:\([^)]{0,40}\)\s*)?(?:provides|states|reads|permits|allows|governs|requires|sets\s+forth|:)"
    r"|\b(?:[Pp]ursuant\s+to|[Uu]nder)\s+(?:Federal\s+)?Rule\s+(?:of\s+Evidence\s+)?702,\s+(?:a|an)\s+(?:witness|expert)"
    r"|\bis\s+(?:Rule|Fed(?:eral|\.)?\s+R(?:ule|\.)?\s+(?:of\s+)?Evid(?:ence|\.)?)\s+702\b[^:]{0,60}:"
    r"|\b[Tt]he\s+[Rr]ule\s+(?:provides|permits|states|reads)\b"
    r"|\bmay\s+testify\s+(?:if|when)\s*[:\u201c\"]*\s*\((?:a|1)\)")


# The judge's own quotation of the rule's earlier text, word for word: (d) as it read from 2011 ("the expert has reliably
# applied the principles and methods to the facts of the case") or before 2000 ("may testify thereto"). A paraphrase
# ("the principles and methods employed by the expert have been reliably applied") is not.
OLD_702_VERBATIM_RE = re.compile(r"the\s+expert\s+has\s+reliably\s+applied\s+the\s+principles\s+and\s+methods\s+to\s+the\s+facts\s+of\s+the\s+case"
                                 r"|may\s+testify\s+thereto\s+in\s+the\s+form\s+of\s+an\s+opinion\s+or\s+otherwise", re.I)
# Fed. R. Evid. 702 as amended Dec. 1, 2023.
CURRENT_702 = ("A witness who is qualified as an expert by knowledge, skill, experience, training, or education may testify "
               "in the form of an opinion or otherwise if the proponent demonstrates to the court that it is more likely "
               "than not that: (a) the expert’s scientific, technical, or other specialized knowledge will help the trier "
               "of fact to understand the evidence or to determine a fact in issue; (b) the testimony is based on "
               "sufficient facts or data; (c) the testimony is the product of reliable principles and methods; and (d) "
               "the expert’s opinion reflects a reliable application of the principles and methods to the facts of the "
               "case.")


RULE_TEXT_START_RE = re.compile(r"[\u201c\"]?\s*A\s+witness\s+who\s+is\s+qualified|\u201c")
LEAD_702_DEFAULT = "Federal Rule of Evidence 702 provides:"


def lead_702(text):
    """The words that introduce the amended rule's text: the judge's own lead-in when the judge's unit opens with a
    sentence that ends in a colon before the rule's words (Judge Morgan: "Rule 702 of the Federal Rules of Evidence
    governs the admissibility of expert witness testimony:"), else LEAD_702_DEFAULT, where the judge's sentence runs
    into the earlier text ("Rule 702 provides that an expert witness \u201cqualified ..."), which the amended text cannot
    finish."""
    m = RULE_TEXT_START_RE.search(text or "")
    lead = (text[:m.start()] if m else "").strip()
    if lead.endswith(":") and 3 <= len(lead.split()) <= 30 and "\u201c" not in lead and "\u201d" not in lead:
        return lead
    return LEAD_702_DEFAULT


def quotes_old_702(text):
    """The unit gives Rule 702's text before its Dec. 1, 2023 amendment as the rule's own words (RULE_702_SPEAKS_RE)."""
    return bool(OLD_702_RE.search(text)) and bool(RULE_702_SPEAKS_RE.search(text))


def mark_superseded(blocks):
    """Mark each unit quoting Rule 702's text before its Dec. 1, 2023 amendment (quotes_old_702): "superseded" (left
    out) when the judge's rulings on the standard since then carry the amended text, else "stale" (kept, marked). A
    court's statement of the reliability prong in the old rule's words (Huss) is not the rule's text and stays."""
    amended = any(NEW_702_RE.search(u["text"]) for b in blocks if (b.get("date") or "") >= AMENDED_702 for u in b["units"])
    for b in blocks:
        for u in b["units"]:
            old = quotes_old_702(u["text"])
            u["superseded"] = old and amended
            u["stale"] = old and not amended


def outside_quotes(text):
    return QUOTED_RE.sub(" ", text)


# Words of the case before the court, outside a quotation: "here", "in this case", a party by its role in the case
# ("Plaintiffs must show", not "the plaintiff must show"), and the court's findings.
HERE_RE = re.compile(r"(?<![\w\[\]-])(?:[Hh]ere(?![\w-])(?!\s+(?:and|in)\s+there)|[Ii]n this (?:case|action|lawsuit|matter|litigation|proceeding)"
                     r"|(?:the|this) (?:instant|present) (?:case|action|motion|matter|suit|lawsuit)|[Tt]his (?:lawsuit|litigation))")
ROLE_NAME_RE = re.compile(r"(?<![\w\u2019'-])(?<!the )(?<!The )(?<!a )(?<!A )(?<!an )(?<!An )(?<!each )(?<!any )(?<!every )(?<!that )"
                          r"(?<!such )(?<!no )(?<!non)(?:Plaintiffs?|Defendants?|Movants?|Petitioners?|Respondents?|Claimants?"
                          r"|Intervenors?|Debtors?|Appellants?|Appellees?)(?:[\u2019']s?)?(?![\w-])")
FINDING_RE = re.compile(r"\b[Tt]he Court (?:finds|found|concludes|agrees|disagrees|is (?:not )?persuaded|holds|grants|denies"
                        r"|will grant|will deny|now turns)\b")
# A decree ("IT IS HEREBY ORDERED that Defendant's Motion is MOOT IN PART and DENIED IN PART", "The motion is DENIED in
# all other respects"): the ruling's order, not the standard.
DECREE_RE = re.compile(r"\bI\s?T\s+I\s?S\s+(?:(?:HEREBY|FURTHER)\s+)*ORDERED\b|\b(?:is|are)\s+(?:hereby\s+)?(?:GRANTED|DENIED|DISMISSED|MOOT)\b")
TITLE_WORD_RE = re.compile(r"[A-Z][A-Za-z\u2019'-]{3,}")
GENERIC_TITLE = set("""company companies corporation corp insurance inc llc ltd limited partnership services service united states
state america american national international louisiana parish orleans new city county department sheriff office officer board
school district bank trust group holdings holding enterprises industries marine offshore oil gas energy production exploration
petroleum shipping transportation transport construction contractors contracting systems solutions technologies health
healthcare medical hospital center centers foundation university college church association properties property management
realty development investments capital financial mutual casualty fire indemnity general life surety guaranty assurance
underwriters lloyds lloyd's syndicate subscribing certain london market estate succession others other unknown does john jane
various defendants plaintiffs respondent petitioner commissioner secretary director warden attorney sheriff's federal government
agency administration security commission authority port harbor terminal fleet towing vessel barge versus civil action section
judge magistrate matter complaint petition order reasons motion dismiss summary judgment court courts rule rules circuit supreme
procedure evidence code codes statute statutes fifth constitution amendment congress title article chapter eastern western
middle district appeals justice products liability litigation""".split())


def party_words(title):
    """Distinctive words of a case title ("Joseph v. Ericksen Krentel, LLP" -> {"Joseph", "Ericksen", "Krentel"})."""
    return {w for w in TITLE_WORD_RE.findall(title or "") if w.lower().strip("\u2019'") not in GENERIC_TITLE}


FAMILY_DROP = frozenset("inc llc l l c lp llp ltd co corp corporation company et al the of and a an".split())


def family_root(title):
    """The other side of a case title, normalized ("Howard v. BP Exploration & Production, Inc. et al" -> "bp exploration
    production"): cases of one family share it. None without a "v."."""
    parts = re.split(r"\s+v(?:s)?\.?\s+", title or "", maxsplit=1)
    if len(parts) < 2:
        return None
    words = [w for w in re.findall(r"[a-z0-9]+", parts[1].lower()) if w not in FAMILY_DROP]
    return " ".join(words) or None


def mark_parties(blocks, by_rid):
    """Each unit's "party": it names, outside its citations, a party of the case it was written in. Each block keeps
    its case's title ("title")."""
    for b in blocks:
        b["title"] = (by_rid.get(b["rid"]) or {}).get("title") or ""
        words = party_words((by_rid.get(b["rid"]) or {}).get("title") or "")
        for u in b["units"]:
            u["party"] = bool(words and words & set(TITLE_WORD_RE.findall(prop_text(u["segs"]))))


_VOCAB = None


def vocab():
    """Word counts over the opinion texts (data/scorecard_vocab.json), for telling a word the PDF split."""
    global _VOCAB
    if _VOCAB is None:
        try:
            _VOCAB = json.loads((DATA / "scorecard_vocab.json").read_text(encoding="utf-8")).get("words") or {}
        except (OSError, ValueError):
            _VOCAB = {}
    return _VOCAB


WORD_RUN_RE = re.compile(r"[A-Za-z]+")


def split_words(text):
    """Words the PDF split with a space ("inve nt", "rejoin s"): the two runs joined make a word the opinions use
    often, one run is rarer than the whole, and the second is not a word of its own ("a", "i")."""
    V = vocab()
    out = []
    toks = [(m.group(0), m.start(), m.end()) for m in WORD_RUN_RE.finditer(text)]
    for (a, s1, e1), (b, s2, _e2) in zip(toks, toks[1:]):
        if s2 != e1 + 1 or text[e1] != " " or not b[0].islower() or len(a) < 2 or (s1 and text[s1 - 1] in "'\u2019"):
            continue
        j = V.get((a + b).lower(), 0)
        if len(b) == 1:
            if b not in ("a", "i") and j >= 5:
                out.append(a + " " + b)
            continue
        if j >= 20 and min(V.get(a.lower(), 0), V.get(b.lower(), 0)) < j:
            out.append(a + " " + b)
    return out


def rejoin_split(text):
    """Text with each word the PDF split joined when the split is plain: one run is far rarer than the whole word
    (a quarter of its count), or the second run is one letter ("rejoin s")."""
    V = vocab()
    toks = [(m.group(0), m.start(), m.end()) for m in WORD_RUN_RE.finditer(text)]
    cut = []                       # positions of the spaces to take out
    k = 0
    while k + 1 < len(toks):
        (a, s1, e1), (b, s2, _e2) = toks[k], toks[k + 1]
        ok = s2 == e1 + 1 and text[e1] == " " and b[0].islower() and len(a) >= 2 and not (s1 and text[s1 - 1] in "'\u2019")
        if ok:
            j = V.get((a + b).lower(), 0)
            if len(b) == 1:
                ok = b not in ("a", "i") and j >= 5
            else:
                ok = j >= 20 and min(V.get(a.lower(), 0), V.get(b.lower(), 0)) * 4 < j
        if ok:
            cut.append(e1)
            k += 2
        else:
            k += 1
    for p in reversed(cut):
        text = text[:p] + text[p + 1:]
    return text


# A sentence that opens on a case's name and goes on in lower case: a citation whose reporter the PDF's text lost, run
# into the next sentence ("Danziger & De Llano, L.L.P. v. Margan Verkamp, L.L.C., as controverted by opposing
# affidavits, must be taken as true").
CAPTION_RUN_RE = re.compile(
    r"^(?!(?:In|Under|See|Pursuant|As|For|Following|Citing|Applying|Per|With|After|Before|Since|When|Although|Because"
    r"|Like|Unlike|Similarly|Likewise|The|This|That|These|Those|A|An|Courts?|Here|Thus|Accordingly|However)\b)"
    r"(?:(?:[A-Z][\w.&'\u2019-]*|&|of|and|the|de|la|du|for),?\s+){1,10}v\.\s+"
    r"(?:(?:[A-Z][\w.&'\u2019-]*|&|of|and|the|de|la|du|for),?\s+){0,9}[A-Z][\w.&'\u2019-]*,\s+"
    r"(?!(?:and|or|which|who|whose|the|a|an)\b)[a-z]")


def flawed(u):
    """A unit whose text carries a slip: curly quotation marks that do not pair, a word split in two, or a citation's
    case name run into the next sentence."""
    t = prop_text(u["segs"])
    return (t.count("\u201c") != t.count("\u201d") or bool(split_words(t))
            or bool(u["segs"] and isinstance(u["segs"][0], str) and CAPTION_RUN_RE.match(u["segs"][0])))


def usable(u):
    """A unit the draft can carry: a general statement of law whose citations all resolved, citing no record, that
    does not refer to the opinion it came from or to the case before the court, name a party of that case, or speak
    in the first person outside a quotation."""
    if u["specific"] or u["rec"] or u["amb"] or u["words"] < 4 or u.get("party") or u.get("superseded"):
        return False
    bare = outside_quotes(prop_text(u["segs"]))
    return not (BACKREF_RE.search(bare) or (not u.get("block") and FIRST_PERSON_RE.search(bare)) or HERE_RE.search(bare)
                or ROLE_NAME_RE.search(bare) or FINDING_RE.search(bare) or DECREE_RE.search(bare))


HOLD_WORD_RE = re.compile(r"[a-z0-9]+")
HOLD_ARTICLES = {"the", "a", "an"}
HOLD_LEAD_RE = re.compile(
    r"^(?:(?:however|indeed|of course|nevertheless|nonetheless|moreover|furthermore|further|additionally|also|thus|"
    r"accordingly|still|but|and|yet|rather|instead|in addition|importantly|notably|finally|first|second|third|"
    r"similarly|likewise|conversely|in short|in other words|that said|even so|therefore|hence|consequently|"
    r"on the other hand|at the same time|again|as such|in sum|in any event|significantly|critically)\b ?)+")


def hold_keys(u):
    """The forms of a unit's own words that decide whether a ruling states the draft's sentence: the letters and
    digits of its prose (citations aside), run together, so a PDF's broken word ("d raw", "n onmoving"), a hyphen
    ("non-moving"), and "can not" read as the judge wrote them; a leading connective ("However," "Indeed,") is
    passed over. The second form also passes over the articles, the third over both. Two units state the same
    sentence when one form agrees: "liberally construe" is not "construe", and "her claim" is not "his claim"."""
    toks = HOLD_WORD_RE.findall(prop_text(u["segs"]).lower().replace("\u2019", "'"))
    s = HOLD_LEAD_RE.sub("", " ".join(toks)).split()
    return {"".join(s), "".join(w for w in s if w not in HOLD_ARTICLES)}


def hold_run(u):
    """The letters and digits of a unit's prose run together, a leading connective passed over: hold_keys's first form."""
    toks = HOLD_WORD_RE.findall(prop_text(u["segs"]).lower().replace("\u2019", "'"))
    return "".join(HOLD_LEAD_RE.sub("", " ".join(toks)).split())


_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
_RUNS = {}                    # ruling -> (its text's letters and digits run together, where each page starts, page numbers)
_SENT_END = re.compile(r"(?:[.?!:;)\]\u201d\"\u2019]|[.?!\u201d\"\u2019]\d{1,3})$")
_LEAD_WORDS = re.compile(r"(?:\b(?:however|indeed|moreover|furthermore|further|additionally|also|thus|therefore|accordingly"
                         r"|still|but|and|yet|rather|instead|in addition|importantly|notably|finally|first|second|third"
                         r"|similarly|likewise|conversely|in short|in other words|that said|even so|of course|hence"
                         r"|consequently|nevertheless|nonetheless|again|as such|in sum|in any event|significantly"
                         r"|critically|on the other hand|at the same time)\s*,?\s*)+$")


def ruling_pages(rid):
    """A ruling's text by page, [(page number, lower-cased text)], the reader's pages (standards_text): a CM/ECF stamp
    closes its page, so the text after "Page N of M" is page N + 1."""
    case, doc = rid.split("|", 1)
    try:
        raw = (TEXTS / f"{case.replace(':', '_')}_{doc}.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [(n, "\n".join(lines).lower().replace("\u2019", "'")) for n, lines in stx._pages(raw)]


def ruling_run(rid):
    hit = _RUNS.get(rid)
    if hit is None:
        runs, starts, nums, k = [], [], [], 0
        for n, t in ruling_pages(rid):
            r = _NOT_ALNUM.sub("", t)
            starts.append(k)
            nums.append(n)
            runs.append(r)
            k += len(r)
        hit = _RUNS[rid] = ("".join(runs), starts, nums)
    return hit


def _raw_at(text, q):
    """The offset in a page's text of the q-th letter or digit of its run."""
    for m in HOLD_WORD_RE.finditer(text):
        n = m.end() - m.start()
        if q < n:
            return m.start() + q
        q -= n
    return len(text)


_VOLUME_RE = re.compile(r"^(\d+ \D+?) \d+$")


def cite_needles(u):
    """What a ruling's text shows of the unit's authorities after the sentence: each one's volume and reporter
    ("308 F. App'x"), so a short form ("308 F. App'x at 820") counts; a Westlaw number whole."""
    out = []
    for k in u["keys"]:
        m = _VOLUME_RE.match(k) if " WL " not in k else None
        out.append(_NOT_ALNUM.sub("", (m.group(1) if m else k).lower().replace("\u2019", "'")))
    return [n for n in out if len(n) >= 4]


def text_holds(rid, run, needles=()):
    """The page on which ruling rid's text states the sentence whose letters and digits are `run`, as a sentence of
    its own (a sentence's end, or its opening connective, before it; a sentence's end after it) and, when the
    unit cites authorities, citing one of them (`needles`) within HOLD_CITE_AFTER letters and digits; else None."""
    full, starts, nums = ruling_run(rid)
    p = full.find(run) if len(run) >= HOLD_TEXT_MIN else -1
    if p < 0:
        return None
    pages = None
    while p >= 0:
        pages = pages or ruling_pages(rid)
        i = bisect.bisect_right(starts, p) - 1
        j = bisect.bisect_right(starts, p + len(run) - 1) - 1
        a = _raw_at(pages[i][1], p - starts[i])
        b = _raw_at(pages[j][1], p + len(run) - 1 - starts[j]) + 1
        before = (pages[i - 1][1] if i else "") + "\n" + pages[i][1][:a]
        before = _LEAD_WORDS.sub("", before.rstrip(" \t\n\u201c\"\u2018'([")).rstrip()
        after = pages[j][1][b:] + ("\n" + pages[j + 1][1] if j + 1 < len(pages) else "")
        after = after.lstrip(" \t\n")
        end = p + len(run)
        if ((not before.strip() or _SENT_END.search(before[-4:])) and after[:1] in ".?!;:\u201d\"'"
                and (not needles or any(full.find(n, end, end + HOLD_CITE_AFTER) >= 0 for n in needles))):
            return nums[i]
        p = full.find(run, p + 1)
    return None


def cites_any(u):
    return bool(u["keys"]) or any("lit" in s for s in _walk(u["segs"]))


def wording(u):
    """A unit's wording, for counting which wording the judge uses: its own words with spacing and quotation marks
    evened out, and the authorities it cites."""
    t = prop_text(u["segs"]).replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.;:)])", r"\1", t)
    return (t, tuple(u["keys"]))


def lean_of(topic, text):
    props = ck.match(topic, text)
    leans = {p.lean for p in ck.CHECKLIST.get(topic, []) if p.key in props and p.lean}
    return leans.pop() if len(leans) == 1 else ""


def dice(a, b):
    if not a or not b:
        return 0.0
    return 2 * len(a & b) / (len(a) + len(b))


def jaccard(a, b):
    if not a or not b:
        return 0.0
    i = len(a & b)
    return i / (len(a) + len(b) - i)


CONTENT_STOP = frozenset("""a an and are as at be by can court courts for from has have if in into is it its may must
not of on or that the their there these this those to under when where which who will with""".split())


def content_words(text):
    return frozenset(w for w in WORD_RE.findall(text.lower()) if w not in CONTENT_STOP and len(w) > 2)


class Standard:
    """One judge's sections on one standard, grouped: what the draft is built from.

    Rulings that are copies (the same section issued the same day in several dockets, or twice in one docket) count
    once: `reps` holds one ruling for each set of copies, newest first, and every count (N, sup, csup) is of them."""

    def __init__(self, topic, blocks):
        self.topic, self.blocks = topic, blocks            # blocks newest first
        mark_superseded(blocks)
        self.groups = cluster(blocks)
        self.rids = []
        for b in blocks:
            if b["rid"] not in self.rids:
                self.rids.append(b["rid"])
        self.place = {rid: i for i, rid in enumerate(self.rids)}
        self.date = {b["rid"]: b["date"] for b in blocks}
        self.case = {rid: rid.split("|")[0] for rid in self.rids}
        self.gsets = {rid: set() for rid in self.rids}
        for b in blocks:
            for u in b["units"]:
                self.gsets[b["rid"]].add(u["g"])
        self.copy = self._copies()
        self.reps = [r for r in self.rids if self.copy[r] == r]
        self.N = len(self.reps)
        self.K = min(self.N, RECENT_POOL)
        self.recent = set(self.reps[:self.K])
        for g in self.groups:
            g["reps"] = {self.copy[r] for r in g["rids"]}
        self.sup = [len(g["reps"]) for g in self.groups]
        self.last = [max(self.date[r] for r in g["rids"]) for g in self.groups]
        # each group's place in each ruling: (block index, unit index) of its first unit there
        self.where = []
        for g in self.groups:
            w = {}
            for bi, ui in g["members"]:
                w.setdefault(self.blocks[bi]["rid"], (bi, ui))
            self.where.append(w)
        self.templates = self._templates()
        self.template = self._current_template()
        self.cur_rids = self._current_pool()
        self.M = len(self.cur_rids)
        self.current = set(self.cur_rids)
        self.csup = [len(g["reps"] & self.current) for g in self.groups]
        self.rsup = [len(g["reps"] & self.recent) for g in self.groups]
        self.version = [self._version(gi) for gi in range(len(self.groups))]
        self.props = [set(ck.match(topic, prop_text(self.unit(v)["segs"]))) if v else set() for v in self.version]
        self.words = [content_words(prop_text(self.unit(v)["segs"])) if v else frozenset() for v in self.version]

    def unit(self, nu):
        return self.blocks[nu[0]]["units"][nu[1]]

    # ---- copies and versions

    def _copies(self):
        """Each ruling -> the ruling that stands for its copies: rulings of one day whose sections hold the same
        sentences (COPY_DICE) or that share a docket; rulings of one family of related cases (family_root, FAMILY_MIN
        dockets or more) whose sections hold the same sentences, whatever the day."""
        parent = {r: r for r in self.rids}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def join(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                if self.place[ra] < self.place[rb]:
                    parent[rb] = ra
                else:
                    parent[ra] = rb
        by_date = collections.defaultdict(list)
        for r in self.rids:
            by_date[self.date[r]].append(r)
        for rs in by_date.values():
            for i in range(1, len(rs)):
                for j in range(i):
                    a, b = rs[i], rs[j]
                    if self.case[a] == self.case[b] or dice(self.gsets[a], self.gsets[b]) >= COPY_DICE:
                        join(a, b)
        title = {}
        for b in self.blocks:
            title.setdefault(b["rid"], b.get("title") or "")
        by_root = collections.defaultdict(list)
        for r in self.rids:
            root = family_root(title.get(r))
            if root:
                by_root[root].append(r)
        for rs in by_root.values():
            if len({self.case[r] for r in rs}) < FAMILY_MIN:
                continue
            for i in range(1, len(rs)):
                for j in range(i):
                    a, b = rs[i], rs[j]
                    if self.case[a] != self.case[b] and dice(self.gsets[a], self.gsets[b]) >= COPY_DICE:
                        join(a, b)
        return {r: find(r) for r in self.rids}

    def _templates(self):
        """The rulings grouped into versions of the section, newest first: a ruling joins the version whose core (the
        recurring groups in half its rulings or more) it matches best by Dice's coefficient, TEMPLATE_DICE or more;
        else it starts one. Only recurring groups (in two rulings or more) count."""
        temps = []
        for rid in self.reps:
            s = {g for g in self.gsets[rid] if self.sup[g] >= 2}
            if not s:
                continue
            best, bv = None, 0.0
            for t in temps:
                n = len(t["rids"])
                core = {g for g, c in t["count"].items() if 2 * c >= n}
                v = dice(s, core)
                if v > bv:
                    best, bv = t, v
            if best is not None and bv >= TEMPLATE_DICE:
                best["rids"].append(rid)
                best["count"].update(s)
            else:
                temps.append({"rids": [rid], "count": collections.Counter(s)})
        return temps

    def _newest_by_case(self, rids, limit):
        """The newest ruling of each docket among `rids` (newest first), up to `limit` dockets."""
        out, seen = [], set()
        for r in rids:
            c = self.case[r]
            if c in seen:
                continue
            seen.add(c)
            out.append(r)
            if len(out) >= limit:
                break
        return out

    def _current_template(self):
        """The rulings of the version the judge uses now. A version counts when two of its rulings or more share three
        usable sentences or more in half of its newest rulings (its core): the version of the newest ruling among
        those; else the version with the largest core of two or more; else None (the newest rulings, whatever their
        version). Each docket's newest ruling votes once."""
        of = {}
        for ti, t in enumerate(self.templates):
            for r in t["rids"]:
                of[r] = ti
        votes, first = collections.Counter(), {}
        for r in self._newest_by_case(self.reps, CURRENT_POOL):
            ti = of.get(r)
            if ti is None:
                continue
            votes[ti] += 1
            first.setdefault(ti, self.place[r])
        ok = [any(usable(self.unit(m)) for m in g["members"]) for g in self.groups]

        def core(ti):
            pool = set(self._pool_of(self.templates[ti]["rids"], version=True))
            if len(pool) < 2:
                return 0
            need = max(2, math.ceil(TEMPLATE_SHARE * len(pool)))
            return sum(1 for gi, g in enumerate(self.groups) if ok[gi] and len(g["reps"] & pool) >= need)
        cands = [ti for ti in votes if len(self.templates[ti]["rids"]) >= 2]
        cores = {ti: core(ti) for ti in cands}
        strong = [ti for ti in cands if cores[ti] >= 3]
        if strong:
            best = min(strong, key=lambda ti: first[ti])
        else:
            good = [ti for ti in cands if cores[ti] >= 2]
            if not good:
                return None
            best = max(good, key=lambda ti: (cores[ti], votes[ti], -first[ti]))
        return self.templates[best]["rids"]

    def _pool_of(self, rids, version=False):
        pool = self._newest_by_case(rids, CURRENT_POOL)
        if version and len(pool) < 3 and len(rids) >= FILL_MIN:
            # a version of one or two dockets: a docket's second newest ruling counts too
            count = collections.Counter(self.case[r] for r in pool)
            for r in rids:
                if len(pool) >= 3:
                    break
                if r in pool or count[self.case[r]] >= PER_DOCKET:
                    continue
                count[self.case[r]] += 1
                pool.append(r)
            pool.sort(key=lambda r: self.place[r])
        if pool:
            top = dt.date.fromisoformat(self.date[pool[0]])
            keep = [r for r in pool if (top - dt.date.fromisoformat(self.date[r])).days <= 366 * CURRENT_YEARS]
            pool = keep if len(keep) >= min(3, len(pool)) else pool[:3]
        return pool

    def _current_pool(self):
        """The rulings the draft's sentences are counted in: the current version's newest ruling of each docket, up
        to CURRENT_POOL, within CURRENT_YEARS of its newest (three at least; a docket's second newest ruling when the
        version stands in fewer than three dockets); without a version, the newest rulings."""
        return self._pool_of(self.template or self.reps, version=self.template is not None)

    # ---- wordings

    def _version(self, gi):
        """The wording the draft uses for a group: of its usable members (those with a citation when any has one),
        the wording most of the current version's rulings use (each ruling votes once), then of the recent rulings,
        then of all, each ruling's vote weighing WORDING_DECAY times the vote of the ruling just newer; on a tie
        (within WORDING_TIE), a neutral wording over one that names a party's sex, then the newest."""
        members = [(bi, ui) for bi, ui in self.groups[gi]["members"] if usable(self.blocks[bi]["units"][ui])]
        if not members:
            return None
        cited = [m for m in members if cites_any(self.unit(m))]
        if cited:
            members = cited
        for pool in (self.current, self.recent, None):
            votes, seen = collections.Counter(), set()
            for m in members:                                  # newest first
                rep = self.copy[self.blocks[m[0]]["rid"]]
                if (pool is not None and rep not in pool) or rep in seen:
                    continue
                votes[wording(self.unit(m))] += WORDING_DECAY ** len(seen)
                seen.add(rep)
            if votes:
                break
        if not votes:
            return members[0]

        def neutral(m):
            t = outside_quotes(prop_text(self.unit(m)["segs"]))
            return not GENDERED_RE.search(NEUTRAL_RE.sub(" ", t))
        # A slip of one ruling ("within or without the United State. Id. § 206.", a quotation never closed, a word
        # the PDF split) gives way to a clean copy of the same sentence.
        clean = [m for m in members if not flawed(self.unit(m))]
        if clean and len(clean) < len(members):
            members = clean
            votes = collections.Counter({w: c for w, c in votes.items() if any(wording(self.unit(m)) == w for m in clean)})
            if not votes:
                return clean[0]
        # wordings within WORDING_TIE of the most votes tie: a neutral one, then the newest
        best = max(votes.values())
        tops = [m for m in members if votes.get(wording(self.unit(m)), 0) >= best * (1 - WORDING_TIE)]
        return next((m for m in tops if neutral(m)), tops[0])

    def holders(self, g):
        """The rulings whose section states the draft's wording of group g, one for each set of copies, newest first:
        [(ruling, page)]. A unit holds it when its own words match the wording's (HOLD_JACCARD), whatever its group;
        a ruling of the HOLD_TEXT_POOL newest whose section does not, when its text states the sentence word for word
        (text_holds)."""
        v = self.version[g]
        if not v:
            return []
        vu = self.unit(v)
        vs, vn = vu["sh"], len(vu["sh"])
        vw = hold_keys(vu)
        out, seen = [], set()
        for bi, b in enumerate(self.blocks):
            rep = self.copy[b["rid"]]
            if rep in seen:
                continue
            for u in b["units"]:
                sh = u["sh"]
                if not sh or len(sh) < 0.6 * vn or len(sh) > vn / 0.6:
                    continue
                # the ruling states the sentence in the draft's words: every word, none added ("construe" is not
                # "liberally construe"; "her claim" is not "his claim")
                if jaccard(sh, vs) >= HOLD_JACCARD and hold_keys(u) & vw:
                    out.append((b["rid"], u["page"]))
                    seen.add(rep)
                    break
        # a newest ruling whose section does not state it, and whose text does, word for word (newer than the
        # SRC_MAX-th ruling found, which the draft lists last)
        run, needles = hold_run(vu), cite_needles(vu)
        last = self.place[out[SRC_MAX - 1][0]] if len(out) >= SRC_MAX else len(self.rids)
        more = False
        for rid in self.reps[:HOLD_TEXT_POOL]:
            if self.place[rid] > last:
                break
            if rid in seen:
                continue
            page = text_holds(rid, run, needles)
            if page is not None:
                out.append((rid, page))
                seen.add(rid)
                more = True
        if more:
            out.sort(key=lambda x: self.place[x[0]])
        return out

    # ---- relations between groups

    def together(self, a, b):
        """The share of the rulings holding the rarer of two groups that hold both."""
        A, B = self.groups[a]["reps"], self.groups[b]["reps"]
        return len(A & B) / max(1, min(len(A), len(B)))

    def alternative(self, g, h):
        """Two wordings of one sentence: they seldom stand in one ruling together (ALT_TOGETHER), and either they
        state a proposition of the checklist in common and share words (ALT_WORDS), or they cite one authority at one
        page for a rule the checklist names for one of them at most and share more words (ALT_PIN_WORDS): "The
        movant alone bears the burden of presenting evidence and arguments to establish good cause" and "It is the
        movant's burden alone to adduce evidence and arguments that clearly establish good cause," each citing In re
        Clarke, 94 F.4th at 508. Two sentences the checklist reads as different rules are never one sentence."""
        if self.together(g, h) >= ALT_TOGETHER:
            return False
        if self.props[g] & self.props[h]:
            return jaccard(self.words[g], self.words[h]) >= ALT_WORDS
        if self.props[g] and self.props[h]:
            return False
        return bool(self.pins(g) & self.pins(h)) and jaccard(self.words[g], self.words[h]) >= ALT_PIN_WORDS

    def pins(self, g):
        """The authorities group g's wording cites in its own citations (a parenthetical's aside), each with the first
        page cited: {(authority, page)}. A citation without a page is left out."""
        memo = self.__dict__.setdefault("_pins", {})
        if g not in memo:
            out = set()
            v = self.version[g]
            for x in (self.unit(v)["segs"] if v else ()):
                if isinstance(x, dict) and x.get("c") is not None:
                    m = PIN_PAGE_RE.match((x.get("pin") or "").strip())
                    if m:
                        out.add((x["c"], m.group(1)))
            memo[g] = out
        return memo[g]

    def order(self, gs):
        """The judge's order of the groups gs. The spine is the newest ruling of the current version that holds the
        most of them, in its own order; each other group goes where it agrees with the most pair orders in the
        judge's rulings that hold both (a current ruling counts CURRENT_WEIGHT times)."""
        gs = list(dict.fromkeys(gs))
        if len(gs) < 2:
            return gs
        pos = collections.defaultdict(dict)
        for g in gs:
            for rid, w in self.where[g].items():
                if self.copy[rid] == rid:
                    pos[rid][g] = w
        pair = collections.Counter()
        for rid, d in pos.items():
            if len(d) < 2:
                continue
            w = CURRENT_WEIGHT if rid in self.current else 1
            items = sorted(d.items(), key=lambda kv: kv[1])
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    pair[(items[i][0], items[j][0])] += w
        pool = [r for r in (self.cur_rids or []) if len(pos.get(r, {})) >= 2] or \
               [r for r in self.reps if len(pos.get(r, {})) >= 2]
        if pool:
            spine = max(pool, key=lambda r: (len(pos[r]), -self.place[r]))
            seq = [g for g, _w in sorted(pos[spine].items(), key=lambda kv: kv[1])]
        else:
            seq = [gs[0]]
        rest = sorted((g for g in gs if g not in seq), key=lambda g: (-self.csup[g], -self.sup[g], g))
        for g in rest:
            if not any(pair[(x, g)] or pair[(g, x)] for x in seq):
                # never beside the others: by its place in its own section
                bi, ui = self.version[g]
                share = ui / max(1, len(self.blocks[bi]["units"]) - 1)
                seq.insert(round(share * len(seq)), g)
                continue
            best_i, best_v = 0, None
            for i in range(len(seq) + 1):
                v = sum(pair[(x, g)] for x in seq[:i]) + sum(pair[(g, y)] for y in seq[i:])
                if best_v is None or v > best_v:
                    best_i, best_v = i, v
            seq.insert(best_i, g)
        return seq

    def breaks(self, order):
        """Paragraph breaks between consecutive groups of the draft: a break where most of the judge's rulings that
        hold both, one right after the other, start a new paragraph between them (the current version's first); the
        NEWEST_BREAKS newest current rulings that hold them so decide when they agree."""
        out = [False]
        for a, b in zip(order, order[1:]):
            newest = []
            for rid in self.cur_rids:                          # newest first
                v = self._break_at(a, b, rid, order)
                if v is not None:
                    newest.append(v)
                    if len(newest) == NEWEST_BREAKS:
                        break
            if len(newest) == NEWEST_BREAKS and len(set(newest)) == 1:
                out.append(newest[0])
                continue
            votes = [0, 0]
            for pool in (self.current, None):
                votes = [0, 0]
                for rid, (bb, ub) in self.where[b].items():
                    if pool is not None and rid not in pool:
                        continue
                    wa = self.where[a].get(rid)
                    if not wa or wa[0] != bb or wa[1] >= ub:
                        continue
                    between = [self.blocks[bb]["units"][k]["g"] for k in range(wa[1] + 1, ub)]
                    if any(x in order for x in between):
                        continue
                    pa, pb = self.blocks[bb]["units"][wa[1]]["para"], self.blocks[bb]["units"][ub]["para"]
                    votes[pa != pb] += 1
                if votes[0] or votes[1]:
                    break
            if votes[0] or votes[1]:
                out.append(votes[1] > votes[0])
            else:
                bi, ui = self.version[b]
                u = self.blocks[bi]["units"]
                out.append(ui == 0 or u[ui - 1]["para"] != u[ui]["para"])
        return out

    def _break_at(self, a, b, rid, order):
        """Whether ruling rid starts a new paragraph between groups a and b, standing one right after the other
        there (no draft group between them); None when it does not hold them so."""
        wb, wa = self.where[b].get(rid), self.where[a].get(rid)
        if not wa or not wb or wa[0] != wb[0] or wa[1] >= wb[1]:
            return None
        units = self.blocks[wb[0]]["units"]
        if any(units[k]["g"] in order for k in range(wa[1] + 1, wb[1])):
            return None
        return units[wa[1]]["para"] != units[wb[1]]["para"]

    def before_in_source(self, g):
        """The group of the unit just before group g's wording in the ruling it comes from (None at a section's start)."""
        bi, ui = self.version[g]
        return self.blocks[bi]["units"][ui - 1]["g"] if ui else None

    def run_of(self, g, used, other_rx=(), lead=()):
        """The sentences that follow group g's wording in its paragraph, in order, that the draft does not state: the
        run of usable recurring units after it, up to a unit the draft states, a unit on another optional subject
        (other_rx), or the paragraph's end."""
        bi, ui = self.version[g]
        units = self.blocks[bi]["units"]
        para = units[ui]["para"]
        out = [g]
        lead_rx = [rx for rx in lead] if lead else []
        k = ui - 1
        while k >= 0 and units[k]["para"] == para and units[k]["g"] not in used:
            u = units[k]
            text = prop_text(u["segs"])
            first = prop_text(self.unit(self.version[out[0]])["segs"]) if self.version[out[0]] else ""
            needs = bool(ANAPHOR_RE.match(first.lstrip("“\"‘' ")))
            if not (usable(u) and self.version[u["g"]] and (self.sup[u["g"]] >= 2 or needs)):
                break
            if not (any(rx.search(text) for rx in lead_rx) or needs):
                break
            out.insert(0, u["g"])
            k -= 1
        k = ui + 1
        while k < len(units) and units[k]["para"] == para and units[k]["g"] not in used:
            u = units[k]
            text = prop_text(u["segs"])
            if any(rx.search(text) for rx in other_rx):
                break
            h = u["g"]
            if usable(u) and self.sup[h] >= 2 and self.version[h] and h not in out:
                out.append(h)
            k += 1
        return out


# A sentence that leans on the one before it ("This standard ...", "It requires ..."); not the expletive "It is well
# settled that", "It is long axiomatic that", "It is the movant's burden to".
ANAPHOR_RE = re.compile(r"^(?:This|These|That|Those|Such|They|Under (?:this|that|these) (?:rule|standard|test)"
                        r"|The [Rr]ule(?!\s+(?:of|that|is\s+well)\b)"
                        r"|It(?!\s+(?:is|was|has (?:long )?been|remains)\s+(?:(?:also|long|now|well|firmly|clearly|equally|therefore|thus|not|by now)\s+)*"
                        r"[\u201c\"\u2018']?\s*(?:settled|established|axiomatic|clear|true|well[- ]|beyond|undisputed|elementary|fundamental|important|necessary"
                        r"|appropriate|proper|improper|insufficient|sufficient|enough|incumbent|within|up to|for (?:the|a)\b|the (?:law|rule|province|duty|burden"
                        r"|role|function|responsibility|movant|nonmovant|moving|nonmoving|non-moving|plaintiff|defendant|party|court|Court)\b)))\b")
CONNECTIVE_RE = re.compile(
    r"^(?:However|Nevertheless|Nonetheless|Moreover|Furthermore|Further|Additionally|Also|Thus|Therefore|Accordingly|"
    r"Finally|Lastly|Still|Indeed|Similarly|Likewise|Instead|Rather|Notably|Importantly|Conversely|Consequently|Hence|"
    r"In addition|In other words|In short|In sum|That said|Even so|Of course|Then|Thereafter|First|Second|Third|And|But|Yet|So)"
    r"(?:,\s+|\s+(?=[a-z“\"‘'(\[]))")


def strip_connective(segs):
    """The unit's segments without a leading connective ("Furthermore, the court ..." -> "The court ..."), for a
    sentence whose source sentence before it is not before it in the draft."""
    if not segs or not isinstance(segs[0], str):
        return segs
    m = CONNECTIVE_RE.match(segs[0])
    if not m:
        return segs
    rest = segs[0][m.end():]
    if not rest:
        return segs
    if rest[0] in "“\"‘'([":
        i = 1
        while i < len(rest) and not rest[i].isalpha():
            i += 1
        if i < len(rest) and rest[i].islower() and rest[i - 1] != "[":
            rest = rest[:i] + "[" + rest[i].upper() + "]" + rest[i + 1:]
        elif i < len(rest) and rest[i].islower():
            rest = rest[:i] + rest[i].upper() + rest[i + 1:]
    else:
        rest = rest[0].upper() + rest[1:]
    return [rest] + list(segs[1:])


def alt_classes(st, gs):
    """The groups gs joined into classes of alternative wordings of one sentence (union of st.alternative pairs)."""
    parent = {g: g for g in gs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    gs = list(gs)
    for i in range(len(gs)):
        for j in range(i):
            if st.alternative(gs[i], gs[j]):
                a, b = find(gs[i]), find(gs[j])
                if a != b:
                    parent[max(a, b)] = min(a, b)
    out = collections.defaultdict(list)
    for g in gs:
        out[find(g)].append(g)
    return list(out.values())


def slot_neighbors(st, g):
    """[(group before, group after)] of group g's first unit in each ruling holding it (one ruling for each set of
    copies); None at a section's start or end."""
    out = []
    for rid, (bi, ui) in st.where[g].items():
        if st.copy[rid] != rid:
            continue
        us = st.blocks[bi]["units"]
        out.append((us[ui - 1]["g"] if ui > 0 else None, us[ui + 1]["g"] if ui + 1 < len(us) else None))
    return out


NAME_WORD_RE = re.compile(r"(?<=[\w,;:)\u201d\"] )[A-Z][a-z]{2,}")


def docket_bound(st, g):
    """Group g's wording names a capitalized word (not opening a sentence) that only one docket's sections on the
    standard use: a party or a place of that case ("whether the nondiverse, forum-citizen defendants, Carey and
    Bazinet, are improperly joined")."""
    memo = st.__dict__.setdefault("_bound", {})
    if g in memo:
        return memo[g]
    seen = st.__dict__.get("_name_dockets")
    if seen is None:
        seen = collections.defaultdict(set)
        for b in st.blocks:
            for u in b["units"]:
                for w in NAME_WORD_RE.findall(prop_text(u["segs"])):
                    seen[w].add(st.case[b["rid"]])
        st.__dict__["_name_dockets"] = seen
    v = st.version[g]
    memo[g] = bool(v) and any(len(seen[w]) < 2 for w in NAME_WORD_RE.findall(prop_text(st.unit(v)["segs"])))
    return memo[g]


COURT_WORDS = {}          # content word -> dockets whose sections (any judge, any standard) use it; set by build()
CASE_WORD_DOCKETS = 5     # case_bound: a word fewer dockets' sections use, court-wide, is a word of the case ...
CASE_WORD_USES = 2        # ... when its ruling's text uses it this many times outside the section


def court_words(per):
    """COURT_WORDS from every judge's sections on every standard."""
    seen = collections.defaultdict(set)
    for blocks in per.values():
        for b in blocks:
            case = b["rid"].split("|", 1)[0]
            for u in b["units"]:
                for w in content_words(prop_text(u["segs"])):
                    seen[w].add(case)
    COURT_WORDS.clear()
    COURT_WORDS.update({w: len(c) for w, c in seen.items()})


def case_bound(st, g, others):
    """Group g's wording holds a content word that the other wordings of its sentence (`others`) do not hold, that
    fewer than CASE_WORD_DOCKETS dockets' sections use court-wide (COURT_WORDS) and only one docket's sections on this
    standard, and that its own ruling's text uses CASE_WORD_USES times outside the section: a word of the case ("Courts may take judicial
    notice of federal regulatory materials in the public record" in a ruling on a medical device, beside "Courts may
    also consider documents that are a matter of public record")."""
    v = st.version[g]
    if not v or not others:
        return False
    seen = st.__dict__.get("_word_dockets")
    if seen is None:
        seen = collections.defaultdict(set)
        for b in st.blocks:
            for u in b["units"]:
                for w in content_words(prop_text(u["segs"])):
                    seen[w].add(st.case[b["rid"]])
        st.__dict__["_word_dockets"] = seen
    extra = [w for w in st.words[g] - set().union(*(st.words[h] for h in others))
             if w.isalpha() and len(seen[w]) < 2 and COURT_WORDS.get(w, len(seen[w])) < CASE_WORD_DOCKETS]
    if not extra:
        return False
    b = st.blocks[v[0]]
    text = " ".join(t for _n, t in ruling_pages(b["rid"]))
    section = " ".join(u["text"] for u in b["units"]).lower().replace("\u2019", "'")
    for w in extra:
        pat = re.compile(r"\b" + re.escape(w) + r"\b")
        if len(pat.findall(text)) - len(pat.findall(section)) >= CASE_WORD_USES:
            return True
    return False


def slot_joins(st, classes, short):
    """The classes of `short` (indexes into `classes`, each short of the draft alone) joined where their wordings
    stand in one place of the judge's sections (SLOT_BOTH, SLOT_ONE) and never in one ruling together; the checklist
    never reads them as different rules. Returns lists of class indexes, each two or more."""
    of = {g: i for i, c in enumerate(classes) for g in c}
    parent = {i: i for i in short}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def same(a, b):
        return a is not None and b is not None and (a == b or (a in of and b in of and of[a] == of[b]))
    nb = {g: slot_neighbors(st, g) for i in short for g in classes[i]}
    reps = {i: set().union(*(st.groups[g]["reps"] for g in classes[i])) for i in short}
    short = sorted(short)
    for x in range(len(short)):
        for y in range(x):
            i, j = short[x], short[y]
            if reps[i] & reps[j]:
                continue
            hit = False
            for g in classes[i]:
                for h in classes[j]:
                    if st.props[g] and st.props[h] and not (st.props[g] & st.props[h]):
                        continue
                    if docket_bound(st, g) or docket_bound(st, h):
                        continue
                    wj, shared = jaccard(st.words[g], st.words[h]), len(st.words[g] & st.words[h])
                    for pa, na in nb[g]:
                        for pb, nb_ in nb[h]:
                            sp, sn = same(pa, pb), same(na, nb_)
                            if (sp and sn and shared >= SLOT_SHARED and wj >= SLOT_BOTH) or ((sp or sn) and wj >= SLOT_ONE):
                                hit = True
                                break
                        if hit:
                            break
                    if hit:
                        break
                if hit:
                    break
            if hit:
                a, b = find(i), find(j)
                if a != b:
                    parent[max(a, b)] = min(a, b)
    out = collections.defaultdict(list)
    for i in short:
        out[find(i)].append(i)
    return [v for v in out.values() if len(v) > 1]


# A sentence's tie to an optional subject beyond the subject's own words: liberal construction to pro se pleadings.
SUBJECT_TIES = {"prose": re.compile(r"liberal(?:ly)?\s+constru|constru\w*\s+(?:\w+\s+)?liberally", re.I)}


SAME_RULE_WORDS = 0.12      # same_rule: content words shared (Jaccard) ...
SAME_RULE_TOGETHER = 0.5    # ... by two wordings the judge's rulings seldom hold together


def same_rule(st, a, b):
    """Two sentences of the draft state one rule: the checklist reads the same propositions in both, they share
    SAME_RULE_WORDS of their content words, and the judge's rulings seldom state both (together() under
    SAME_RULE_TOGETHER)."""
    return (bool(st.props[a]) and st.props[a] == st.props[b] and jaccard(st.words[a], st.words[b]) >= SAME_RULE_WORDS
            and st.together(a, b) < SAME_RULE_TOGETHER)


def orphaned(st, g, chosen):
    """Group g's wording continues the sentence before it in its paragraph, on an optional subject (subjects_for()),
    that the draft does not state: g leans on it (dangles(): "However, liberal construction cannot be used to expand
    jurisdiction") and speaks to the subject (its words, SUBJECT_TIES) or leans past a stripped connective ("It ...").
    g goes with its subject ("Because D'Aquin proceeds pro se, his filings are construed liberally")."""
    v = st.version[g]
    if not v or not v[1]:
        return False
    units = st.blocks[v[0]]["units"]
    prev, me = units[v[1] - 1], units[v[1]]
    if prev["para"] != me["para"] or prev["g"] in chosen:
        return False
    own = prop_text(me["segs"])
    if not dangles(own):
        return False
    text = prop_text(prev["segs"])
    for k, _l, rx in subjects_for(st.topic):
        if k == st.topic or not rx.search(text):
            continue
        tie = SUBJECT_TIES.get(k)
        if rx.search(own) or (tie and tie.search(own)) or dangles(prop_text(strip_connective(me["segs"]))):
            return True
    return False


def fallback(st):
    """With no version the judge repeats: the usable sentences of the newest of the judge's three newest sections
    whose usable sentences the judge states most elsewhere (two usable sentences at least)."""
    def kept(rid):
        out, prev = [], False
        for b in st.blocks:
            if b["rid"] != rid:
                continue
            for k, u in enumerate(b["units"]):
                ok = usable(u) and bool(st.version[u["g"]])
                # a sentence that leans on the one before it ("The rule allows a defendant to seek dismissal")
                # stays out with it
                if (ok and k and not prev and b["units"][k - 1]["para"] == u["para"]
                        and dangles(prop_text(strip_connective(u["segs"])))):
                    ok = False
                if ok:
                    out.append(u["g"])
                prev = ok
        return list(dict.fromkeys(out))
    best, bk = None, None
    for rid in st.reps[:FALLBACK_POOL]:
        gs = kept(rid)
        if len(gs) < 2:
            continue
        k = (sum(st.sup[g] for g in gs), len(gs), -st.place[rid])
        if bk is None or k > bk:
            best, bk = gs, k
    if best is None:
        best = kept(st.reps[0])
    return best


def assemble(st):
    """The draft for one judge and standard. The sentences of the version of the section the judge uses now that
    stand in TEMPLATE_SHARE of its current rulings (counting alternative wordings of one sentence together and taking
    the wording the judge uses most), and stand in one of its three newest; in the judge's order and paragraphs;
    the authorities the judge cites most added as "see also" citations where another wording of the very sentence
    cites them; and the optional paragraphs. Returns (paragraphs of groups, extras, authority counts, the keys the
    draft cites, see-also additions {group: [segments]})."""
    G, M = st.groups, st.M
    share = TEMPLATE_SHARE if st.template else CURRENT_SHARE
    need = max(2, math.ceil(share * M)) if M >= 3 else M
    newest = set(st.cur_rids[:NEWEST_HOLD])
    lead = st.cur_rids[0] if st.cur_rids and M <= SMALL_POOL else None
    # a sentence of one ruling alone that carries a slip (a quotation never closed) stays out
    cands = [g for g in range(len(G)) if st.version[g] and st.csup[g] >= 1 and not (st.sup[g] < 2 and flawed(st.unit(st.version[g])))]
    # the judge's NEWEST_HOLD newest current rulings all state it: the judge's current wording, though older rulings
    # of the version do not (Judge Papillion's three rulings of 2026 on summary judgment add Anderson's sentences on a
    # material fact and a genuine dispute to the version's older form)
    fresh = set(st.cur_rids[:NEWEST_HOLD]) if M > NEWEST_HOLD else None

    def enough(reps):
        # with a small current pool, a sentence of the newest current ruling the judge recites elsewhere too
        small = lead in reps and len(reps) >= 2
        return small or bool(fresh and fresh <= reps) or (len(reps & st.current) >= need and bool(reps & newest))

    def best(cls):
        # the wording most current rulings use, then the newest; a wording with words of its own case (case_bound)
        # gives way to a general one
        if len(cls) > 1:
            plain = [g for g in cls if not case_bound(st, g, [h for h in cls if h != g])]
            if plain:
                cls = plain
        return max(cls, key=lambda g: (st.csup[g], st.last[g], st.sup[g], -g))
    def stated_elsewhere(cls):
        # with a small current pool, a sentence of the newest current ruling alone in the sections, citing authority,
        # that another current ruling's text states word for word, with the same authority, on the last page of its
        # section or the next: that section was cut short (Judge Vitter's Dillon section ends at "Here," before the
        # sentence on the safe harbor's notice that Perkins's section states). A sentence that recurs farther on is
        # the judge's reasoning on the facts ("The forum-selection clause is mandatory.").
        if not lead:
            return False
        for g in cls:
            if G[g]["reps"] != {lead} or not st.version[g]:
                continue
            vu = st.unit(st.version[g])
            run, needles = hold_run(vu), cite_needles(vu)
            if not needles or dangles(prop_text(strip_connective(vu["segs"]))):
                continue
            for r in st.cur_rids[1:]:
                pages = [u["page"] for b in st.blocks if b["rid"] == r for u in b["units"]]
                page = text_holds(r, run, needles) if pages else None
                if page is not None and max(pages) <= page <= max(pages) + 1:
                    return True
        return False
    chosen, short = [], []
    classes = alt_classes(st, cands)
    for i, cls in enumerate(classes):
        if enough(set().union(*(G[g]["reps"] for g in cls))) or stated_elsewhere(cls):
            chosen.append(best(cls))
        else:
            short.append(i)
    # wordings in one place of the judge's sections, each short of the draft alone
    for ks in slot_joins(st, classes, short):
        cls = [g for k in ks for g in classes[k]]
        if enough(set().union(*(G[g]["reps"] for g in cls))):
            chosen.append(best(cls))
    if len(chosen) < 2:
        chosen = fallback(st)
    chosen = [g for g in chosen if not orphaned(st, g, chosen)]
    # two sentences of one rule the judge does not state together ("A motion under Rule 60(b) must be made within a
    # reasonable time." beside Rule 60(c)'s fuller wording): the one more current rulings state, then the fuller
    drop = set()
    for i, a in enumerate(chosen):
        for b in chosen[i + 1:]:
            if a not in drop and b not in drop and same_rule(st, a, b):
                drop.add(min((a, b), key=lambda g: (st.csup[g], st.sup[g], len(st.words[g]), -g)))
    chosen = [g for g in chosen if g not in drop]

    # the authorities the judge cites most on the standard (each set of copies counts once)
    auth_n = collections.Counter()
    for rid in st.reps:
        keys = set()
        for b in st.blocks:
            if b["rid"] == rid:
                for u in b["units"]:
                    keys.update(u["keys"])
        auth_n.update(sorted(keys))

    def keys_of(gs):
        out = set()
        for g in gs:
            out.update(st.unit(st.version[g])["keys"])
        return out

    in_draft = keys_of(chosen)
    seealso = {}
    top = sorted(auth_n.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_AUTH]
    for key, n in top:
        if key in in_draft or n < max(2, TOP_AUTH_SHARE * st.N):
            continue
        # another wording of a draft sentence that cites the authority itself (not inside a parenthetical)
        for g in chosen:
            seg = None
            vu = st.unit(st.version[g])
            names = {sc.authority(k)["s"] for k in vu["keys"]}
            if sc.authority(key)["s"] in names:
                continue
            for bi, ui in G[g]["members"]:
                u = st.blocks[bi]["units"][ui]
                if not usable(u) or not u["sh"] or not vu["sh"]:
                    continue
                lo, hi = sorted((len(u["sh"]), len(vu["sh"])))
                if lo < SEE_LENGTH * hi or jaccard(u["sh"], vu["sh"]) < SEE_JACCARD:
                    continue
                seg = next((s for s in u["segs"] if isinstance(s, dict) and s.get("c") == key and s.get("f") != "I"), None)
                if seg is not None:
                    break
            if seg is not None:
                add = {k: v for k, v in seg.items() if k in ("c", "pin")}
                keep = [t for t in (seg.get("tail") or []) if isinstance(t, str) and WEIGHT_PAREN_RE.fullmatch(t.strip())]
                if keep:
                    add["tail"] = keep
                seealso.setdefault(g, []).append(add)
                in_draft.add(key)
                break

    # an authority the judge cites most for a rule that a draft sentence states in other words (the checklist's
    # proposition, standards_checklist.py): "see also" on that sentence ("accept all well-pleaded facts as true ...
    # Spivey; see also Lovick", where the judge's older form of the section cites Lovick for the rule)
    vprops = {g: set(ck.match(st.topic, st.unit(st.version[g])["text"])) for g in chosen}
    for key, n in top:
        if key in in_draft or n < max(2, TOP_AUTH_SHARE * st.N):
            continue
        best, bk, bseg = None, None, None
        for h in range(len(G)):
            v = st.version[h]
            if not v or st.sup[h] < 2 or not usable(st.unit(v)):
                continue
            seg = next((x for x in st.unit(v)["segs"] if isinstance(x, dict) and x.get("c") == key and x.get("f") != "I"), None)
            if seg is None:
                continue
            k = (st.sup[h], st.last[h], -h)
            if bk is None or k > bk:
                best, bk, bseg = h, k, seg
        if best is None:
            continue
        hp = set(ck.match(st.topic, st.unit(st.version[best])["text"]))
        if not hp:
            continue
        pick, pk = None, None
        for g in chosen:
            gp = vprops[g]
            if not (gp & hp) or len(seealso.get(g, [])) >= SEE_MAX:
                continue
            pj = len(gp & hp) / len(gp | hp)
            wj = jaccard(st.words[g], st.words[best])
            # the judge's sentence and the draft's share words, not a proposition alone
            if pj < SEE_PROPS or wj < SEE_WORDS:
                continue
            k = (pj, wj, st.sup[g], -g)
            if pk is None or k > pk:
                pick, pk = g, k
        if pick is None:
            continue
        add = {k: v for k, v in bseg.items() if k in ("c", "pin")}
        votes = pin_votes(st, G[best]["members"], key)
        if votes:
            add["pin"] = sorted(votes.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))[0][0]
        add["pin"] = rule_pin(st.topic, key, st.words[pick]) or add.get("pin") or ""
        keep = [t for t in (bseg.get("tail") or []) if isinstance(t, str) and WEIGHT_PAREN_RE.fullmatch(t.strip())]
        if keep:
            add["tail"] = keep
        seealso.setdefault(pick, []).append(add)
        in_draft.add(key)
    for g, adds in seealso.items():
        for a in adds:
            hist = history_of(st, a["c"])
            if hist:
                a["tail"] = list(a.get("tail") or []) + [hist]
                in_draft.update(c["c"] for c in hist["c"] if c.get("c"))
        adds.sort(key=lambda a: cite_rank(a["c"]))

    order = st.order(chosen)
    brk = st.breaks(order)
    paras = []
    for g, b in zip(order, brk):
        if b or not paras:
            paras.append([])
        paras[-1].append(g)
    extras = optional(st, set(order), paras)
    top_extra = most_cited(st, set(order), paras, extras, auth_n, in_draft)
    if top_extra:
        extras.append(top_extra)
    return paras, extras, auth_n, in_draft, seealso


COURT = {}      # build(): every judge's sections, for rule_pin()
SEE_PIN_WORDS = 0.3


def court_cites(topic):
    """{authority: [(content words of the unit, page)]}: every judge's citations (not Id.) on the standard."""
    memo = COURT.setdefault("_cites", {})
    if topic not in memo and "_per" in COURT:
        out = collections.defaultdict(list)
        for (_code, t), blocks in COURT["_per"].items():
            if t != topic:
                continue
            for b in blocks:
                for u in b["units"]:
                    words = None
                    for x in u["segs"]:
                        if isinstance(x, dict) and x.get("c") and x.get("f") != "I" and (x.get("pin") or "").strip():
                            if words is None:
                                words = content_words(prop_text(u["segs"]))
                            out[x["c"]].append((words, x["pin"].strip()))
        memo[topic] = out
    return memo.get(topic, {})


def rule_pin(topic, key, words):
    """The page the court's rulings on the standard give `key` for the rule a draft sentence states: the page most of
    the citations in sentences sharing SEE_PIN_WORDS of the draft sentence's words give it (ties to the page of the
    likest sentence). Judge Papillion cites Pearson v. Callahan at 231 for the court's discretion over the order of the
    two prongs; the sentence that receives it as "see also" states the two prongs, which the court's rulings cite to
    Pearson at 232. None when no sentence of the court's is that close."""
    votes, best = collections.Counter(), {}
    for w, pin in court_cites(topic).get(key, ()):
        j = jaccard(words, w)
        if j >= SEE_PIN_WORDS:
            votes[pin] += 1
            best[pin] = max(best.get(pin, 0), j)
    if not votes:
        return None
    return sorted(votes, key=lambda p: (-votes[p], -best[p], p))[0]


def history_of(st, key):
    """The subsequent history the judge's full citations of `key` on the standard give it, the form most of the
    rulings write (rule 10.7): Lavespere, "abrogated on other grounds by Little v. Liquid Air Corp., 37 F.3d 1069,
    1075 n.14 (5th Cir. 1994) (en banc) (per curiam)", in Judge Vitter's Rule 54(b) rulings. None when none does."""
    votes, form = collections.Counter(), {}
    for rid in st.reps:
        found = None
        for b in st.blocks:
            if b["rid"] != rid or found:
                continue
            for u in b["units"]:
                for x in u["segs"]:
                    if not (isinstance(x, dict) and x.get("c") == key and x.get("f") != "I"):
                        continue
                    for t in x.get("tail") or []:
                        if isinstance(t, dict) and t.get("h") and t.get("c"):
                            found = t
                            break
                    if found:
                        break
                if found:
                    break
        if found:
            sig = (found["rel"], tuple(c.get("c") for c in found["c"]))
            votes[sig] += 1
            form.setdefault(sig, found)
    if not votes:
        return None
    sig = sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return form[sig]


def most_cited(st, used, paras, extras, auth_n, in_draft):
    """An optional paragraph for the authorities the judge cites most on the standard (TOP_AUTH, in TOP_AUTH_SHARE of
    the rulings) that the draft does not cite: for each, the judge's sentence citing it in the most rulings, unless it
    repeats a draft sentence; in the judge's order, after the draft."""
    flat = [g for p in paras for g in p]
    xs = [g for e in extras for g in e["groups"]]
    taken = set(used) | set(xs)
    cited = set(in_draft)
    for g in xs:
        cited.update(st.unit(st.version[g])["keys"])
    groups = []
    top = sorted(auth_n.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_AUTH]
    for key, n in top:
        if key in cited or n < max(2, TOP_AUTH_SHARE * st.N):
            continue
        best, bk = None, None
        for g in range(len(st.groups)):
            v = st.version[g]
            if g in taken or not v or st.sup[g] < 2 or old_702_only(st, g):
                continue
            if not any(isinstance(x, dict) and x.get("c") == key and x.get("f") != "I" for x in st.unit(v)["segs"]):
                continue
            if dangles(opening(st, g)):     # leans on the sentence before it ("As the removing party, it")
                continue
            if any(st.alternative(g, h) or jaccard(st.words[g], st.words[h]) >= DUP_WORDS for h in flat + groups):
                continue
            if any(jaccard(st.words[g], st.words[h]) >= ALT_WORDS for h in xs):
                continue
            k = (st.sup[g], st.last[g], -g)
            if bk is None or k > bk:
                best, bk = g, k
        if best is not None and best not in groups:
            groups.append(best)
            cited.update(st.unit(st.version[best])["keys"])
            if len(groups) >= MOST_MAX:
                break
    if not groups:
        return None
    groups = [g for g in st.order(flat + groups) if g in groups]
    return {"key": "cited", "label": "Authorities the judge cites most", "after": len(paras) - 1,
            "n": max(shown_n(st, g) for g in groups), "groups": groups}


WEIGHT_PAREN_RE = re.compile(r"\((?:en banc|per curiam|en banc\) \(per curiam|plurality opinion|mem\.)\)", re.I)

# The subjects of optional paragraphs: (key, label, the words that mark a sentence on the subject, the standards the
# subject is offered on, None for every one). A sentence takes the first subject that matches.
EXTRA_SUBJECTS = [
    ("prose", "Pro se pleadings", re.compile(r"\bpro se\b|self-represented|less stringent standards", re.I), None),
    ("unopposed", "Unopposed motions", re.compile(
        r"\bunopposed\b|\b(?:no|without|any|absence of (?:an? |any )?|lack of (?:an? )?)opposition\b"
        r"|\bfail(?:s|ed|ure)? to (?:file (?:a|an|any) )?(?:oppos(?:e|ition)\b|respon(?:d|se) to (?:the|a|an) motion)"
        r"|\bLocal (?:Civil )?Rule 7\.5\b|\bL\.R\. ?7\.5\b", re.I), None),
    ("cross", "Cross-motions", re.compile(r"cross[- ]motions?", re.I), None),
    ("trialburden", "The movant's burden at trial", re.compile(r"(?:moving party|movant) (?:will )?bears? the burden (?:of proof )?at trial|on which the (?:moving party|movant) (?:will )?bears?|burden of proof at trial(?=[^.]{0,80}\bmov)", re.I), None),
    ("qi", "Qualified immunity", re.compile(r"qualified immunity", re.I), None),
    ("r9b", "Rule 9(b)", re.compile(r"(?<![\d.])9\(b\)|circumstances constituting fraud|who, what, when, where", re.I), None),
    ("attack", "Facial and factual attacks", re.compile(r"facial attack|factual attack|facial challenge|factual challenge", re.I), None),
    ("standing", "Standing", re.compile(
        r"\b(?:Article III|prudential|statutory|constitutional|associational|organizational|third-party) standing\b"
        r"|\bstanding to (?:sue|bring|assert|challenge|seek|pursue|maintain|raise)\b"
        r"|\b(?:has|have|had|lacks?|lacking|establish(?:es|ed|ing)?|demonstrat(?:e|es|ed|ing)|show(?:s|n|ing)?|confer(?:s|red)?"
        r"|possess(?:es)?|without|requisite) standing\b|\bstanding (?:requires|doctrine|inquiry|requirements?|analysis|must)\b"
        r"|\binjury in fact\b|\bfairly traceable\b|irreducible constitutional minimum", re.I), None),
    ("nonmovant", "The nonmovant's burden", re.compile(
        r"go (?:beyond|outside) the pleadings|conclus(?:ory|\[ory\]) allegations|scintilla of evidence|speculative theories"
        r"|unsubstantiated assertions|metaphysical doubt|improbable inferences", re.I), {"r56"}),
    ("outside", "Matters outside the pleadings", re.compile(r"outside (?:of )?the pleadings?|beyond the pleadings|12\(d\)|convert(?:ed|s|ing)? (?:the|a|it|that) (?:Rule 12\(b\)\(6\) )?(?:motion )?(?:in)?to", re.I),
     {"r12b6", "r12c", "r12b1", "r12b2", "r12b3", "r12b5", "r12e", "r12f", "r9b", "amend"}),
    ("notice", "Judicial notice", re.compile(r"judicial notice|public record", re.I), None),
    ("amend", "Leave to amend", re.compile(
        r"leave to amend|\b15\(a\)|opportunity to (?:amend|cure|replead)|\bbest case\b"
        r"|\b(?:amendment|amend|amended (?:complaint|pleading))\b[^.]{0,80}\bfutil|\bfutil(?:e|ity)\b[^.]{0,60}\bamend", re.I), None),
    ("bench", "Bench trial", re.compile(r"bench trial|non-?jury (?:trial|case)|sitting without a jury", re.I), None),
    ("tro", "Temporary restraining orders", re.compile(r"temporary restraining orders?|\bTROs?\b|65\(b\)", re.I), {"injunction"}),
    ("officer", "Federal officer removal", re.compile(r"(?<![\d.])1442\b|federal officer", re.I), {"remand"}),
    ("diversity", "Diversity jurisdiction", re.compile(
        r"complete(?:ly)? diver|diversity of citizenship|citizens? of (?:a )?different states|diverse citizenship"
        r"|\bcitizenship of (?:each|every|all|an? )|\bdomicil", re.I), {"remand", "joinder", "r12b1"}),
    ("cafa", "Class Action Fairness Act", re.compile(r"Class Action Fairness Act|\bCAFA\b|1332\(d\)", re.I), {"remand"}),
    ("amount", "Amount in controversy", re.compile(
        r"amount in controversy|jurisdictional amount|\$75,000|\bart(?:icle)?s?\.? 893\b|specific (?:monetary )?amount"
        r"|facially apparent|legal certainty", re.I), {"remand", "joinder", "r12b1"}),
    ("fedq", "Federal question jurisdiction", re.compile(
        r"federal[- ]question|aris(?:es|ing) under (?:the )?(?:Constitution|federal law|laws)|(?<![\d.])1331\b", re.I),
     {"remand", "joinder", "r12b1"}),
    ("stateLaw", "State law", re.compile(r"\bErie\b|state substantive law|Louisiana substantive law|Louisiana Supreme Court", re.I), None),
]


# A run on a subject takes the sentences on a related subject that stand in it: judicial notice is one of the matters
# outside the pleadings a court may consider.
RELATED_SUBJECTS = {"outside": {"notice"}}

# A subject is not offered on the standard it names: "Qualified immunity" is the qualified-immunity standard itself.
SELF_SUBJECTS = {"qi": "qi", "amend": "amend", "r9b": "r9b"}


def subjects_for(topic):
    """The optional subjects offered on a standard, other than the standard's own subject (SELF_SUBJECTS)."""
    return [(k, label, rx) for k, label, rx, only in EXTRA_SUBJECTS
            if (only is None or topic in only) and SELF_SUBJECTS.get(k) != topic]


# A sentence that cannot open a paragraph: one that leans on the sentence before it. A demonstrative or pronoun first
# ("This", "That is,", "Such motions", "They"), not "This Court" or an expletive "It is well settled"; a contrast or a
# sequence word that stripping leaves ("On the other hand,", "Second,"); "however" set off in its first clause ("If,
# however,", "In a bench trial, however,"); a pronoun subject after an opening phrase ("As the removing party, it");
# "these elements", "those courts" anywhere in it; "such immunity", "this general rule", "of that limitation" in its
# first words ("such as", "those who", "held that courts", "this Court" are not).
DANGLE_OPEN_RE = re.compile(
    r"^(?:This|These|That|Those|Such|They|Them|Their|Its|His|Her|He|She)\b(?!\s+(?:[Cc]ourt|Circuit)\b)"
    r"|^The [Rr]ule\b(?!\s+(?:of|that|is\s+well)\b)"
    r"|^It\b(?!\s+is\s+(?:well|long|axiomatic|clear|settled|true|black[- ]letter|beyond|undisputed|important|necessary|"
    r"appropriate|proper|generally|also well|the (?:movant|moving|plaintiff|defendant|party|burden|province|duty|role|"
    r"function|court|law|rule|policy)|not (?:the|enough|necessary|sufficient|uncommon|unusual|unreasonable))\b)"
    r"|^(?:On the other hand|In contrast|By contrast|Conversely|Otherwise|Nor|Instead|Again|Even then|Even so|As such|"
    r"In that case|In such (?:a )?cases?|In those cases|In either case|In both cases|To that end|For that reason|"
    r"For these reasons|That is|Put differently|Stated differently|In other words|Likewise|Similarly|"
    r"(?:Second|Third|Fourth|Fifth)(?=,)|Finally|Lastly|Next|Then|Thus|Therefore|Accordingly|Consequently|Hence|Moreover|Furthermore|"
    r"Additionally|Also|Still|But|And|Yet|However|Nevertheless|Nonetheless|Indeed|Further|Rather|In addition|"
    r"In short|In sum|Of course|Notably|Importantly|In fact|In particular|Specifically|For example|For instance|In turn|"
    r"At the same time|Put another way|Said differently|Stated another way|In this regard|To be sure)\b")
DANGLE_ANY_RE = re.compile(
    r"^[^.;:“\"]{0,90}?(?<!\band)(?<!\bor),\s+(?:however|though|then|instead|too|therefore|thus|moreover|nevertheless)\s*,"
    r"|^(?!(?:If|When|Where|Once|Because|Although|Though|While|Unless|Until|Before|After|Since|Whether|Even if|"
    r"Even though|Whenever|Wherever)\b)[^.;“\"]{0,80}?,\s+(?:it|they|he|she)\s+(?!is\s+(?:well|long|clear|settled|axiomatic))"
    r"|^[^.]{0,80}?\bsuch\s+(?!(?:as|that)\b)[a-z]"
    r"|^[^.]{0,200}?\b(?:these|those)\s+(?!(?:who|whom|whose|which|that|of|in|with|at|on|for|from|to)\b)[a-z]"
    r"|^[^.]{0,60}?(?:\bthis|\b(?:of|to|in|on|with|for|by|under|from|at|upon|given|despite|meets?|meeting|satisf(?:y|ies|ied)"
    r"|carr(?:y|ies|ied)|bears?|sustains?|discharges?)\s+that)\s+"
    r"(?:(?!Court\b|Circuit\b|[Dd]istrict\b|[Ss]tate\b|an?\b|the\b)[“\"‘]?[\w’'-]+[”\"’,]?\s+){0,2}?(?:limitations?|limits|rules?|standards?|tests?|requirements?|"
    r"roles?|functions?|tasks?|capacity|duty|duties|obligations?|responsibilit(?:y|ies)|statutes?|sections?|"
    r"conclusions?|holdings?|reasoning|propositions?|premises?|interpretations?|readings?|views?|"
    r"inquiry|analysis|burdens?|showing|presumptions?|principles?|framework|approach|factors?|courts?|cases?|"
    r"decisions?|circumstances?|situations?|instances?|provisions?|statutes?|doctrines?|exceptions?|motions?|claims?|"
    r"reasons?|grounds?|power|authority|context|scenarios?|setting|elements?|prongs?|criteria|considerations?|"
    r"conditions?|steps?|showings?|questions?|immunity|relief|remedy|discretion|purpose)\b")


def dangles(text):
    """Whether a sentence leans on the sentence before it (DANGLE_OPEN_RE, DANGLE_ANY_RE)."""
    t = (text or "").lstrip("“\"‘'([ ")
    return bool(DANGLE_OPEN_RE.match(t) or DANGLE_ANY_RE.match(t))


# A footnote number the PDF set against a dollar amount at a sentence's end, with the next sentence run on ("an amount in
# controversy exceeding $75,000.13 “The concept of complete diversity"): the amount reads wrong.
GLUED_NOTE_RE = re.compile(r"\$\d{1,3}(?:,\d{3})+\.\d{1,3}\s+[“\"A-Z]")


# The pleading test of Conley v. Gibson, 355 U.S. 41, 45-46 (1957), that Bell Atlantic Corp. v. Twombly, 550 U.S. 544,
# 562-63 (2007), retired: a sentence stating it is not offered.
RETIRED_RE = re.compile(r"\bno set of facts\b|beyond (?:a )?doubt that the plaintiff can prove", re.I)


def old_702_only(st, g):
    """Whether every ruling that states group g quotes Rule 702 as it read before its Dec. 1, 2023 amendment, on a
    standard whose rulings since carry the amended text (mark_superseded()): a sentence of the judge's superseded
    Rule 702 template."""
    old = getattr(st, "_old702", None)
    if old is None:
        old = st._old702 = {b["rid"] for b in st.blocks if any(u.get("superseded") for u in b["units"])}
    return bool(old) and bool(st.where[g]) and set(st.where[g]) <= old


def offerable(st, g):
    """Whether group g's wording can stand in an optional paragraph: it has one, it is usable(), not flawed(), does
    not run a footnote number into a dollar amount (GLUED_NOTE_RE), does not state a retired test (RETIRED_RE), and
    is not a sentence of a superseded Rule 702 template only (old_702_only())."""
    v = st.version[g]
    if not v:
        return False
    u = st.unit(v)
    text = prop_text(u["segs"])
    return (usable(u) and not flawed(u) and not GLUED_NOTE_RE.search(text) and not RETIRED_RE.search(text)
            and not old_702_only(st, g))


# A draft paragraph that opens on the one before it: an optional paragraph does not go between them ("The current
# version of Rule 702 reflects ..." after the rule's text).
REFERS_BACK_RE = re.compile(r"^(?:The|Its) (?:current|amended|present|revised|new) (?:version|text|form) of\b")


def place_after(st, paras, after):
    """The draft paragraph an optional paragraph placed after paragraph after goes after: past each following paragraph
    whose first sentence refers back to the paragraph before it (dangles(), REFERS_BACK_RE)."""
    while 0 <= after < len(paras) - 1:
        t = prop_text(st.unit(st.version[paras[after + 1][0]])["segs"]).lstrip("“\"‘' ")
        if not (dangles(t) or REFERS_BACK_RE.match(t)):
            break
        after += 1
    return after


def opening(st, g, strip=True):
    """The words group g's wording opens with as a paragraph's first sentence: its connective stripped ("However,")
    when strip, as the writer strips it."""
    segs = st.unit(st.version[g])["segs"]
    return prop_text(strip_connective(segs) if strip else segs)


# A sentence that states only rules the draft states repeats a draft sentence stating one of them when the two share
# SAME_RULE_WORDS of their content words ("For diversity jurisdiction to exist, the amount in controversy must exceed
# $75,000 ... and there must be complete diversity" beside "A federal district court has subject matter jurisdiction
# over a state claim when the amount in controversy [exceeds $75,000] and there is complete diversity").
SAME_RULE_WORDS = 0.25


def repeats_draft(st, g, flat, covered):
    """Whether group g repeats a draft sentence: another wording of one (st.alternative), most of its words
    (DUP_WORDS), or every proposition of the checklist it states with a third of its words (ALT_WORDS), or with
    SAME_RULE_WORDS of the words of a draft sentence stating one of those propositions."""
    for h in flat:
        if st.alternative(g, h) or jaccard(st.words[g], st.words[h]) >= DUP_WORDS:
            return True
    if st.props[g] and st.props[g] <= covered:
        return any(jaccard(st.words[g], st.words[h]) >= (SAME_RULE_WORDS if st.props[g] & st.props[h] else ALT_WORDS)
                   for h in flat)
    return False


def shown_n(st, g):
    """The number of rulings the page shows for group g's sentence (as unit_json() counts them)."""
    return max(st.sup[g], len(st.holders(g)))


# An optional paragraph starts with the sentences that stand right before its first sentence in most of the rulings
# that state them (LEAD_SHARE, two at least), BACK_MAX of them at most, when they state no rule of the checklist (a
# rule of its own belongs to the draft or to "Other rules the judge states"): "Generally, a court may not look beyond
# the plaintiff's complaint ..." before "There is, however, an exception ..." before the exception.
LEAD_SHARE = 0.5
BACK_MAX = 3
# A sentence framed on the case before the court: "Because plaintiff is a pro se litigant, the Court will ...".
CASE_FRAME_RE = re.compile(r"^(?:Because|Since|As|Given that|Here,?|Where, as here,?)\s+(?:the\s+)?(?:pro se\s+)?"
                           r"(?:plaintiffs?|defendants?|petitioners?|movants?|respondents?)\s+(?:is|are|was|were|has|have|proceeds?|filed)\b")
SEQUENCE_RE = re.compile(r"^[“\"‘' ]*(?:Second|Third|Fourth|Fifth|Next|Finally|Lastly)\b")
# An optional paragraph runs on into the judge's next paragraph when that paragraph opens on the subject, and there
# while its sentences stay on the subject or lean on the one before: RUN_PARAS of the judge's paragraphs and RUN_MAX
# sentences at most.
RUN_PARAS = 2
RUN_MAX = 10


def leads_into(st, h, f):
    """Whether group h's sentence stands right before group f's, in the same paragraph, in LEAD_SHARE of the rulings
    that state h (two at least)."""
    n = 0
    for rid, (bi, ui) in st.where[h].items():
        w = st.where[f].get(rid)
        if w and w[0] == bi and w[1] == ui + 1:
            units = st.blocks[bi]["units"]
            if units[ui]["para"] == units[w[1]]["para"]:
                n += 1
    return n >= 2 and n >= LEAD_SHARE * len(st.where[h])


def extra_run(st, g, rx, others, used, taken, flat, covered):
    """The sentences of an optional paragraph that starts from group g's wording, in its ruling's paragraph: back
    from it, the sentences before it while its first sentence leans on the one before (dangles()), or the one before
    is on the subject (rx) and recurs, or the one before stands right before it in most of the rulings that state it
    (leads_into(), BACK_MAX at most); forward, the recurring usable sentences after it, up to a sentence the draft
    states, a sentence on another subject (others), a sentence of another optional paragraph, or the paragraph's end,
    and a sentence that leans on one left out ends it; at the paragraph's end the run goes on into the judge's next
    paragraph when that paragraph opens on the subject (RUN_PARAS, RUN_MAX). Returns (groups, lead): lead is the draft sentence the first
    sentence leans on (the paragraph goes after it), else None; groups is None when the first sentence leans on a
    sentence that no paragraph can have."""
    bi, ui = st.version[g]
    units = st.blocks[bi]["units"]
    para = units[ui]["para"]
    out, lead, back = [g], None, 0
    k = ui - 1
    while True:
        # a sequence word the writer strips ("Second, the Court may consider ...") still leans on the item before
        leans = dangles(opening(st, out[0])) or bool(SEQUENCE_RE.match(prop_text(st.unit(st.version[out[0]])["segs"])))
        if k < 0 or units[k]["para"] != para:
            if leans:
                return None, None
            break
        u = units[k]
        h = u["g"]
        text = subject_text(u["segs"])
        on = bool(rx.search(text))
        co = (not (leans or on) and back < BACK_MAX and h not in used and st.version[h] and not st.props[h]
              and not any(r.search(text) for r in others) and leads_into(st, h, out[0]))
        if not (leans or on or co):
            break
        if leans and not on and any(r.search(text) for r in others):
            return None, None       # the sentence it leans on is on another subject
        if h in used:
            if leans:
                lead = h
            break
        ok = h not in taken and h not in out and offerable(st, h) and not repeats_draft(st, h, flat, covered)
        if not ok or st.sup[h] < 2:
            if leans:
                return None, None   # it leans on a sentence of one ruling ("Because plaintiff is a pro se litigant")
            break
        back += bool(co)
        out.insert(0, h)
        k -= 1
    k, gap, paras_in = ui + 1, False, 1
    while k < len(units) and len(out) < RUN_MAX:
        u = units[k]
        h = u["g"]
        text = subject_text(u["segs"])
        if h in used or h in taken or (any(r.search(text) for r in others) and not rx.search(text)):
            break
        ok = usable(u) and st.sup[h] >= 2 and h not in out and offerable(st, h) and not repeats_draft(st, h, flat, covered)
        if u["para"] != para:
            # the judge's next paragraph continues the paragraph when it opens on the subject with a sentence that
            # can stand here (RUN_PARAS paragraphs at most)
            if not (ok and paras_in < RUN_PARAS and rx.search(prop_text(u["segs"]))
                    and not (gap and dangles(prop_text(st.unit(st.version[h])["segs"])))):
                break
            para, gap, paras_in = u["para"], False, paras_in + 1
        elif paras_in > 1 and not (rx.search(text) or dangles(prop_text(u["segs"]))):
            break       # in a paragraph the run went on into, a sentence off the subject ends it
        if ok and gap and dangles(prop_text(st.unit(st.version[h])["segs"])):
            break
        if ok:
            out.append(h)
        gap = not ok        # whether the sentence just before the next one is left out
        k += 1
    return out, lead


def optional(st, used, paras):
    """Optional paragraphs: for each subject (subjects_for()), the judge's recurring sentence on it that the draft
    leaves out, its alternative wordings counted together (a class of st.alternative), in the wording of the judge's
    recent rulings, with the sentences around it in its paragraph (extra_run()); a first sentence that leans on a
    sentence the paragraph cannot have gives way to the next; placed after the draft paragraph whose sentences come
    before it in the judge's rulings (after the draft sentence it leans on, when it leans on one), in the judge's
    order."""
    covered = set()
    flat = [g for p in paras for g in p]
    for g in flat:
        covered |= st.props[g]
    subjects = subjects_for(st.topic)
    # a related subject offered beside its subject joins it: judicial notice is one of the matters outside the
    # pleadings, and the two make one paragraph
    keys = {k for k, _l, _r in subjects}
    joined = {r: k for k, rel in RELATED_SUBJECTS.items() if k in keys for r in rel if r in keys}
    least = max(2, round(EXTRA_SHARE * st.N))
    by = collections.defaultdict(list)
    for g in range(len(st.groups)):
        if g in used or not offerable(st, g):
            continue
        text = subject_text(st.unit(st.version[g])["segs"])
        for key, _label, rx in subjects:
            if rx.search(text):
                if not repeats_draft(st, g, flat, covered):
                    by[joined.get(key, key)].append(g)
                break
    out, taken = [], set(used)
    for key, label, rx in subjects:
        gs = [g for g in by.get(key, ()) if g not in taken]
        if not gs:
            continue
        if key in RELATED_SUBJECTS:
            rx = re.compile("|".join([rx.pattern] + [r.pattern for k, _l, r in subjects if k in RELATED_SUBJECTS[key]]), rx.flags)
        # each sentence on the subject, its wordings together, in the wording of the judge's recent rulings
        reps = []
        for cls in alt_classes(st, gs):
            n = len(set().union(*(st.groups[g]["reps"] for g in cls)))
            if n < least:
                continue
            # a wording framed on the case before the court ("Because plaintiff is a pro se litigant, ...") gives way
            g = max(cls, key=lambda x: (not dangles(opening(st, x)), not CASE_FRAME_RE.match(opening(st, x)),
                                        st.rsup[x], st.last[x], st.sup[x], -x))
            reps.append((g, n, max(st.last[x] for x in cls)))
        others = [r for k, _l, r in subjects if k != key and k not in RELATED_SUBJECTS.get(key, ())]
        for g, n, last in sorted(reps, key=lambda r: (not dangles(opening(st, r[0])), not CASE_FRAME_RE.match(opening(st, r[0])),
                                                      r[2], r[1], -r[0]), reverse=True):
            if g in taken:
                continue
            groups, lead = extra_run(st, g, rx, others, used, taken, flat, covered)
            if not groups:
                continue
            taken.update(groups)
            r = st.order(flat + groups)
            x = r.index(groups[0])
            after = -1
            if lead is not None:
                after = next(i for i, p in enumerate(paras) if lead in p)
            else:
                for i, p in enumerate(paras):
                    if r.index(p[0]) < x:
                        after = i
            if lead is None:
                after = place_after(st, paras, after)
            out.append({"key": key, "label": label, "after": max(after, 0) if paras else -1,
                        "n": max(shown_n(st, h) for h in groups), "groups": groups, "_at": x})
            break
    core = core_rules(st, used, paras, out)
    if core:
        out.append(core)
    # paragraphs after one draft paragraph stand in the judge's order
    if out:
        r = st.order(flat + [e["groups"][0] for e in out])
        out.sort(key=lambda e: (e["after"], r.index(e["groups"][0])))
    for e in out:
        e.pop("_at", None)
    return out


RESTATE_SHARE = 0.8


def restates(st, g, flat):
    """Whether group g's wording holds RESTATE_SHARE of the content words of a draft sentence (of five words or more)."""
    W = st.words[g]
    return any(len(st.words[h]) >= 5 and len(W & st.words[h]) >= RESTATE_SHARE * len(st.words[h]) for h in flat)


# A sentence restates a draft sentence it shares an authority with (a case, or a statute or rule section) when
# CITED_SHARE of its content words stand in the draft sentence ("the Court must review de novo any of the magistrate
# judge's conclusions to which a party has specifically objected" beside "when a party makes 'specific, written'
# objections ... the district court must undertake a de novo review"), plural and singular counted as one.
CITED_SHARE = 0.5


def authorities(st, g):
    """The authorities group g's wording cites: case keys, and the sections of the statutes and rules it cites
    ("28 U.S.C. § 636(b)(1)(C)" -> "28 U.S.C. § 636")."""
    u = st.unit(st.version[g])
    out = set(u["keys"])
    for s in _walk(u["segs"]):
        if "lit" in s:
            out.add(re.sub(r"\(.*$", "", s["lit"]).strip(" .,;"))
    return out


def _stems(words):
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in words}


def restates_cited(st, g, flat):
    """Whether group g restates a draft sentence it shares an authority with (CITED_SHARE)."""
    A, W = authorities(st, g), _stems(st.words[g])
    if not W:
        return False
    return any(A & authorities(st, h) and len(W & _stems(st.words[h])) >= CITED_SHARE * len(W) for h in flat)


def core_rules(st, used, paras, extras):
    """The optional paragraph "Other rules the judge states": for each rule of the checklist that the judge's sentences
    state in CORE_SHARE of the judge's recent rulings on the standard (two at least) and that neither the draft nor
    another optional paragraph states, the judge's recurring sentence stating it (its wordings counted together, in
    the wording of the judge's recent rulings; one that leans on the sentence before it or repeats a draft sentence
    gives way to the next), the rules the judge states most first, CORE_MAX at most; in the judge's order, after the
    draft paragraph whose sentences come before them. None when the draft states every such rule."""
    flat = [g for p in paras for g in p]
    xs = [g for e in extras for g in e["groups"]]
    covered = set()
    for g in flat + xs:
        covered |= st.props[g]
    taken = set(used) | set(xs)
    stated = collections.defaultdict(set)      # rule: the recent rulings whose sentences state it
    for g in range(len(st.groups)):
        if st.version[g]:
            for p in st.props[g]:
                stated[p] |= st.groups[g]["reps"] & st.recent
    least = max(2, math.ceil(CORE_SHARE * st.K))
    want = sorted((p for p, rs in stated.items() if len(rs) >= least and p not in covered), key=lambda p: (-len(stated[p]), p))
    picked, support = [], {}
    for p in want:
        if p in covered:
            continue
        gs = [g for g in range(len(st.groups)) if g not in taken and g not in picked and p in st.props[g] and offerable(st, g)]
        best, bk = None, None
        for cls in (alt_classes(st, gs) if gs else ()):
            n = len(set().union(*(st.groups[g]["reps"] for g in cls)))
            if n < 2:
                continue
            for g in sorted(cls, key=lambda x: (st.rsup[x], st.last[x], st.sup[x], -x), reverse=True):
                if dangles(opening(st, g)) or repeats_draft(st, g, flat + picked, covered):
                    continue
                # a sentence that holds a draft sentence's words ("All reasonable inferences are drawn in favor of
                # the nonmoving party, but ...") or most of its words with its authority (restates_cited()) is left
                # out; one that states a rule the draft states beside the new one gives way to one that states the
                # new rule alone
                if restates(st, g, flat) or restates_cited(st, g, flat):
                    continue
                k = (not (st.props[g] & covered), n, st.last[g], -g)
                if bk is None or k > bk:
                    best, bk = g, k
                break
        if best is None:
            continue
        picked.append(best)
        support[best] = bk[1]
        covered |= st.props[best]
        if len(picked) >= CORE_MAX:
            break
    if not picked:
        return None
    r = st.order(flat + picked)
    picked.sort(key=r.index)
    x = r.index(picked[0])
    after = -1
    for i, p in enumerate(paras):
        if r.index(p[0]) < x:
            after = i
    after = place_after(st, paras, after)
    return {"key": "core", "label": "Other rules the judge states", "after": max(after, 0) if paras else -1,
            "n": max(shown_n(st, g) for g in picked), "groups": picked}


# ------------------------------------------------------------------------------------------------ writing

QUOTE_SPACE_RE = re.compile(r"(?<=[.,;:!?])\s+(?=[’”])")
DASH_SPACE_RE = re.compile(r"(?<=[’”])\s+(?=—)|(?<=—)\s+(?=[‘“])")


def tidy(text):
    """Spaces the PDF put inside a quotation's close ("statements. ’”") and beside a dash between quotations."""
    return rejoin_split(DASH_SPACE_RE.sub("", QUOTE_SPACE_RE.sub("", text)))


TRAIL_PUNCT_RE = re.compile(r"(?:\s+[:;,]+|\s*[:;,]+)\s*$")
CAPTION_DROP_RE = re.compile(r"(?:^|(?<=\s))(?:(?i:CIVIL\s+ACTION\b|CIV(?:IL)?\.?\s+A(?:CTION)?\.?(?=\s|$)|(?:CASE\s+)?NO[.:]?\s*(?=[\d.]|$)"
                             r"|(?:CASE\s+)?NUMBER[.:]?\s*\d|SECTION\b|(?:(?:CHIEF|DISTRICT|U\.\s?S\.)\s+)?(?:MAG(?:ISTRATE)?\.?\s*)?JUDGE\b"
                             r"|MAG(?:ISTRATE)?\.?(?=\s|$)|c/w\b|APPLIES\s+TO\b|PERTAINS\s+TO\b|THIS\s+DOCUMENT\s+RELATES\b|REF(?:ERENCE)?\s*:"
                             r"|(?:DEFENDANTS?|PLAINTIFFS?|RESPONDENTS?|PETITIONERS?)\.?\s*$)"
                             r"|DIVISION\s*[\"\u201c]?\w{0,2}[\"\u201d]?\s*$|\.\s*\d+-\d+|[\"\u201c][A-Z][\"\u201d]\s*(?:\(\d\))?\s*$|[A-Z]\s*\(\d\)\s*$).*$")
CAPTION_VS_RE = re.compile(r"(?<![\w.])(?:VERSUS|VS?\.)(?=\s|$)", re.I)
CAPTION_HEAD_RE = re.compile(r"(?i)^(?:UNITED STATES DISTRICT COURT|EASTERN DISTRICT OF LOUISIANA|IN THE UNITED STATES)\b")
CAPTION_END_RE = re.compile(r"(?i)^(?:ORDER|REASONS|MEMORANDUM|RULING|JUDGMENT|OPINION|FINDINGS|REPORT|\*\s*\*)")
CAPTION_JOINED_RE = re.compile(r"(?i)\bc/w\b|APPLIES\s+TO|PERTAINS\s+TO|CONSOLIDATED|THIS\s+DOCUMENT\s+RELATES|\bREF(?:ERENCE)?\s*:")
ET_AL_RE = re.compile(r",?\s+ET\.?\s+AL\b.*$", re.I)
SUFFIX = r"(?:INC|CO|CORP|LTD|L\.?L\.?C|L\.?L\.?P|L\.?P|P\.?C|N\.?A|S\.?A|PLC|COMPANY|CORPORATION|INCORPORATED|LIMITED)\.?"
FIRST_PARTY_RE = re.compile(rf"^(.*?\b{SUFFIX})(?:,|\s+AND\s+|\s*&\s*|;)\s*(?!(?:{SUFFIX})(?:\W|$))\S.*$", re.I)
ENTITY_RE = re.compile(rf"(?i)\b(?:UNITED STATES|STATE|INSURANCE|BOARD|DEPARTMENT|PARISH|CITY|COUNTY|ASSOCIATION|BANK|TRUST|GROUP|"
                       rf"SERVICES?|AUTHORITY|DISTRICT|COMMISSION|UNIVERSITY|AMERICA|SYSTEMS?|INDUSTRIES|HOLDINGS|PARTNERS(?:HIP)?|"
                       rf"ENTERPRISES|UNDERWRITERS|LLOYD'?S|GOVERNMENT|OFFICE|AGENCY|SHERIFF|SCHOOL|HOSPITAL|CENTER|CHURCH|JOINT|VENTURE|"
                       rf"FUND|PLAN|ESTATE|COMMITTEE|COUNCIL|UNION|CLUB|FOUNDATION|SOCIETY|LODGE|PORT|CONSTRUCTION|CONTRACTORS|MARINE|"
                       rf"ENERGY|OIL|GAS|PETROLEUM|TRANSPORT\w*|LOGISTICS|SOLUTIONS|PROPERTIES|REALTY|HOMES?|APARTMENTS|CONDOMINIUMS?)\b|\b{SUFFIX}(?=\W|$)")
PERSON_RE = re.compile(r"[A-Z][A-Z'\u2019-]+(?: [A-Z]\.?)?(?: [A-Z][A-Z'\u2019-]+){1,2}")
CAPTION_SMALL = {"of", "for", "the", "and", "or", "at", "in", "on", "to", "by", "de", "du", "la"}
CAPTION_TITLES = {"MR", "MRS", "MS", "DR", "JR", "SR", "ST"}
_JUDGE_WORDS = []


def judge_words():
    """The magistrate judges' names as upper-case words: a caption's right column can carry one over two lines
    ('MAGISTRATE JUDGE KAREN' / 'STAFFING, INC.     WELLS ROBY')."""
    if not _JUDGE_WORDS:
        try:
            mags = json.loads((DATA / "magistrates.json").read_text(encoding="utf-8")).get("judges") or []
        except (OSError, ValueError):
            mags = []
        _JUDGE_WORDS.extend(j["name"].upper().split() for j in mags if j.get("name"))
        _JUDGE_WORDS.append(["-"])
    return _JUDGE_WORDS


def caption_parties(caption):
    """(plaintiff, defendant, joined) as the ruling's caption names them, upper case as written, without "ET AL" and
    the caption's right column (CIVIL ACTION, NO., SECTION, the judges): ("NATHALIE ARCOZ", "UNITED STATES OF
    AMERICA", False); joined is True for a caption of consolidated cases. None without a "VERSUS" or "v." line."""
    raw = [re.sub(r"\s+", " ", l).strip() for l in caption or [] if l and l.strip()]
    lines = [l for l in raw if not CAPTION_HEAD_RE.match(l)]
    k = next((i for i, l in enumerate(lines) if CAPTION_VS_RE.search(l)), None)
    if k is None:
        return None
    joined = sum(1 for l in lines if CAPTION_VS_RE.search(l)) > 1 or any(CAPTION_JOINED_RE.search(l) for l in lines)
    carry = []

    def clean(l):
        nonlocal carry
        for tail in carry:
            if tail and l.upper().rstrip(" *").endswith(" " + " ".join(tail)):
                l = l.rstrip(" *")[:-len(" ".join(tail))]
                break
        carry = []
        m = CAPTION_DROP_RE.search(l)
        if m:
            if re.search(r"(?i)\bJUDGE\b", m.group(0)):
                words = re.split(r"(?i)\bJUDGE\b", m.group(0))[-1].upper().split()
                carry = [n[len(words):] for n in judge_words() if len(n) > len(words) and n[:len(words)] == words]
            l = l[:m.start()]
        return l.strip(" ,;*")
    left, right = CAPTION_VS_RE.split(lines[k], 1)
    plaintiff = [c for c in (clean(l) for l in lines[:k] + [left]) if c]
    defendant = []
    for i, l in enumerate([right] + lines[k + 1:k + 8]):
        if i and (CAPTION_END_RE.match(l) or CAPTION_VS_RE.search(l) or (plaintiff and l.startswith(plaintiff[0]))):
            break
        c = clean(l)
        if not c:
            if i and defendant:
                break
            continue
        defendant.append(c)
        if ET_AL_RE.search(c):
            break

    def join(parts):
        t = ""
        for x in parts:
            t = t + x if t.endswith(("-", "/")) else (t + " " + x if t else x)
        t = re.sub(r"(?<=\d)-\s+(?=[A-Z]\b)", "-", t)                 # "2020- C"
        return re.sub(r"\s*/\s*", "/", t).strip(" ,;")
    p, d = (ET_AL_RE.sub("", join(x)).strip(" ,;") for x in (plaintiff, defendant))
    return (p, d, joined) if p and d else None


def first_party(name):
    """The first of the parties a caption lists on a side (rule 10.2.1(a)): 'TEXAS BRINE COMPANY, LLC AND WICHITA
    PARTNERSHIP' -> 'TEXAS BRINE COMPANY, LLC'; a person among a list, the person."""
    t = name.split(";")[0].strip(" ,")
    t = re.split(r"(?i),\s+(?:AS\s+)?(?:SUCCESSOR|INDIVIDUALLY|IN\s+(?:HIS|HER|ITS|THEIR)\b|D/B/A|F/K/A|N/K/A|ACTING\b)|\s+(?:D/?B/?A|A/K/A|F/K/A)\s", t)[0].strip(" ,")
    m = FIRST_PARTY_RE.match(t)
    return m.group(1).strip(" ,") if m else t


def party_case(party, title="", hint=""):
    """A caption party as a case name's party: a person among a list of parties ("BARRY SALSBURY, BENJAMAN STAMETS,
    ... & FEDERAL INSURANCE COMPANY"), or one whose first name the title's party begins with, by surname (rule
    10.2.1(g)); else the party's words in the title's case."""
    part = party.split(",")[0].strip()
    # "ONE SOURCE ROOFING, INC.", "UNIVERSAL ADCOM, LLC": a business designation after the comma names a company.
    firm = re.match(r"(?i),\s*(?:INC|LLC|L\.L\.C|CORP|CO|LTD|L\.P|LP|LLP|L\.L\.P|N\.A|P\.C|PLC|PLLC|APLC|S\.A)\b", party[len(party.split(",")[0]):])
    if (PERSON_RE.fullmatch(part) and not ENTITY_RE.search(part) and not firm
            and ("," in party or (hint and hint.split()[0].lower() == part.split()[0].lower()))):
        return caption_case(part.split()[-1], title)
    end = len(part) + firm.end() if firm else 0
    if firm and re.search(r"(?i),\s*(?:INC|LLC|L\.L\.C|CORP|LTD|L\.P|LP|LLP)\b", party[end:]):
        # "BREMERMANN MECHANICAL, INC. SIEMENS INDUSTRY, INC.": the next party after the designation (the caption's
        # line break took the comma); not "..., INC. RETIREMENT INCOME PLAN", one party.
        party = party[:end] + ("." if party[end:].startswith(".") else "")
    return caption_case(party, title)


def caption_case(words, title=""):
    """Caption words in a title's case: each word as the title spells it, else capitalized, with T6's small words
    in lower case after the first, a word without a vowel (LLC, LLP) or with periods (L.L.C.) and a Roman numeral
    in capitals, and each part of a joined word ("DRAGADOS/HAWAIIAN") capitalized."""
    upper_title = title.upper() == title
    seen = {w.lower(): w for w in re.findall(r"[\w.'\u2019&/-]+", title or "")}

    def one(w, first):
        t = seen.get(w.lower())
        if t and (not t.isupper() or not upper_title):
            return t
        if not first and w.lower() in CAPTION_SMALL:
            return w.lower()
        core = w.strip(".,;")
        if core.upper() not in CAPTION_TITLES and re.fullmatch(r"(?:[A-Z]\.){2,}[A-Z]?\.?|[B-DF-HJ-NP-TV-Z&]{2,5}|[IVX]{2,4}", core):
            return w
        return re.sub(r"[A-Za-z\u00c0-\u024f][\w'\u2019]*", lambda m: m.group(0).capitalize(), w)
    return " ".join(one(w, i == 0) for i, w in enumerate(words.split()))


def _norm_words(t):
    return [w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if w not in CAPTION_SMALL and w not in ("et", "al", "v", "vs")]


def own_case(name, rid, caption=None):
    """A ruling's name in the ruling's own letters: a caption's accents ('Lycée Français' where the PACER title has
    'Lycee Francais'); a word the ruling's text writes with a capital inside ('LaCour', 'PennyMac') where the name
    has one capital; a short word in capitals before a name ('LA Marche') as the text writes the pair ('La Marche')."""
    import unicodedata
    plain = lambda w: "".join(c for c in unicodedata.normalize("NFKD", w) if not unicodedata.combining(c)).lower()
    accented = {}
    for w in re.findall(r"[^\W\d_]+", " ".join(caption or [])):
        if plain(w) != w.lower():
            accented.setdefault(plain(w), w.lower())
    case, doc = rid.split("|", 1)
    try:
        raw = (TEXTS / f"{case.replace(':', '_')}_{doc}.txt").read_text(encoding="utf-8", errors="replace")[:60000]
    except OSError:
        raw = ""
    words = name.split(" ")
    for i, w in enumerate(words):
        core = re.sub(r"^[^\w]+|[^\w]+$", "", w)
        if len(core) < 2 or not core.isalpha():
            continue
        new = core
        acc = accented.get(plain(core))
        if acc and plain(core) == plain(acc) and core.lower() != acc:
            new = "".join(a.upper() if b.isupper() else a for a, b in zip(acc, core))
        if raw and not re.search(r"[a-z][A-Z]", new) and len(core) >= 4:
            forms = collections.Counter(re.findall(r"(?<![\w])" + re.escape(core) + r"(?![\w])", raw, re.I))
            inner = [(c, f) for f, c in forms.items() if re.search(r"[a-z][A-Z]", f)]
            if inner and max(inner)[0] >= forms.get(core, 0):       # a capital inside is the writer's choice
                new = max(inner)[1]
        if raw and core.isupper() and len(core) <= 3 and i + 1 < len(words) and words[i + 1][:1].isupper():
            nxt = re.sub(r"[^\w].*$", "", words[i + 1])
            pair = collections.Counter(m.group(1) for m in re.finditer(r"(?<![\w])(" + re.escape(core) + r")\s+" + re.escape(nxt) + r"\b", raw, re.I))
            title_form = core.capitalize()
            if pair.get(title_form, 0) > pair.get(core, 0):
                new = title_form
        if new != core:
            words[i] = w.replace(core, new, 1)
    return " ".join(words)


def full_title(title, caption):
    """named()'s title alone."""
    return named(title, caption)[0]


def named(title, caption):
    """(name, whole): a ruling's name by its caption: a PACER title cut at 70 characters ('South Louisiana Electric Cooperative
    Association v. Virginia Transform') takes its party from the caption ('VIRGINIA TRANSFORMER CORP.'), a title cut
    inside the plaintiff's name both parties; a title whose plaintiff the caption names takes the defendant the caption
    names now (Arcoz v. Aymond: the caption reads "NATHALIE ARCOZ VERSUS UNITED STATES OF AMERICA"). A caption of
    consolidated cases completes only a cut defendant whose words it holds."""
    import difflib
    parts = caption_parties(caption)
    if not parts:
        return title, False
    cp, cd, joined = parts
    cd = first_party(cd)
    cut = len(title) >= 68 and not re.search(r"(?i)\bet al\.?\s*$", title)
    m = re.search(r"\s+v\.?\s+", title)
    if not m:
        tw, pw = _norm_words(title), _norm_words(cp)
        if cut and not joined and len(tw) >= 2 and pw[:len(tw) - 1] == tw[:-1] and len(pw) >= len(tw):
            return caption_case(cp, title) + " v. " + party_case(cd, title), True
        return title, False
    first, second = title[:m.start()], re.sub(r"(?i),?\s+et al\.?\s*$", "", title[m.end():]).strip(" ,")
    fw, sw, pw, dw = _norm_words(first), _norm_words(second), _norm_words(cp), _norm_words(cd)
    if cut and second and len(second) <= 12 and cd.lower().startswith(second.lower()):
        return first + " v. " + party_case(cd, title, second), True     # "... Association, Inc. v. In"
    if not dw or not sw:
        return title, False
    if cut:
        # the title's defendant, cut: the caption's, when it starts with the title's words or holds them, the title's
        # last word (perhaps cut) aside
        head = sw[:-1] if len(sw) > 1 else sw
        missing = [w for w in head if w not in dw]
        if dw[:len(head)] == head or (sw[0] in dw[:3] and len(missing) <= (1 if len(sw) >= 4 else 0)):
            return first + " v. " + party_case(cd, title, second), True
        return title, False
    same_case = bool(fw) and all(w in pw for w in fw)
    odd = lambda x: re.match(r"[$\d]", x) or re.search(r"(?i)\b(?:DOE|UNKNOWN|UNIDENTIFIED|ABC|XYZ|EX\s+REL|CAPACITY|IN\s+RE|VERSUS"
                                                    r"|DEFENDANTS?|PLAINTIFFS?)\b|\d$", x)
    if not joined and fw and sw and not set(fw + sw) & set(pw + dw):
        # Rule 10.2: the ruling's caption names the case ("RAYNE UPTON ... VERSUS RODNEY VICKNAIR" on a ruling filed in
        # Hainey v. City of New Orleans); the PACER title is the fallback. Only a title that shares no word with the
        # caption names another case: a caption the PDF split ("ASSOCI ATED") or spelled otherwise keeps the title.
        cp1 = first_party(cp)
        if not odd(cp1) and not odd(cd) and len(cp1) <= 90 and len(cd) <= 90:
            return party_case(cp1, title, cp1) + " v. " + party_case(cd, title, cd), True
    if joined or not same_case or any(w in dw for w in sw) or odd(cd):
        return title, False
    # the caption names a defendant the PACER title does not: the party in the case now
    if ENTITY_RE.search(cd):
        new = caption_case(cd, title)
    else:
        names = [w for w in cd.split(",")[0].split() if not re.fullmatch(r"(?i)jr\.?|sr\.?|ii|iii|iv", w)]
        if not 2 <= len(names) <= 4:
            return title, False
        new = caption_case(names[-1], title)
    if difflib.SequenceMatcher(None, second.lower(), new.lower()).ratio() >= 0.75:
        return title, False                  # a spelling of the same party
    return first + " v. " + new, False


OPEN_SINGLE_RE = re.compile(r"'(?=[\w\[])")
OPEN_DOUBLE_RE = re.compile(r'(?:^|(?<=[\s(\[\u2018\u2014\u2013-]))"(?=\S)')


def typographic(text):
    """The judge's straight quotation marks and apostrophes as typographic ones, as the rest of the draft prints them
    ("plaintiff's" -> "plaintiff’s"; "'show[n]'" -> "‘show[n]’"): a straight single mark after a letter, digit, or
    closing mark is an apostrophe or a closing quotation mark (’), one before a letter an opening mark (‘); a double
    mark opens after a space or an opening mark and closes elsewhere."""
    if "'" not in text and '"' not in text:
        return text
    t = re.sub(r"(?<=[\w.,;:!?)\]%\u2019\u201d])'", "\u2019", text)
    t = OPEN_SINGLE_RE.sub("\u2018", t).replace("'", "\u2019")
    return OPEN_DOUBLE_RE.sub("\u201c", t).replace('"', "\u201d")


# ------------------------------------------------------------------------------------- a ruling's outcome by standard
# A ruling that decides several motions has one outcome on file for the ruling (outcomes.json "outcome") and one for
# each motion ("motions"): Olmstead v. Ochsner (2:26-cv-01412 doc 82) denied a motion to remand and granted a motion
# for partial summary judgment, and its row reads granted. The own cite on the remand standard takes the outcome of
# the motions to remand the ruling decided. A motion's name comes from the Written Opinions Report's links, the
# decretal words of the report's docket text or of the order, or the feed; its tags from MOTION_TAGS.
MOTION_TAGS = [(tag, re.compile(rx, re.I)) for tag, rx in (
    ("arbitration", r"arbitra"),
    ("remand", r"\bremand"),
    ("classcert", r"class cert|certif\w* (?:a |the )?(?:class|collective)|decertif|conditional\w* certif"),
    ("interlocutory", r"interlocutory|1292"),
    ("rrreview", r"objection|report and recommendation|\bR ?& ?R\b|72\(b\)"),
    ("mjreview", r"magistrate|72\(a\)"),
    ("newtrial", r"new trial|59\(a\)"),
    ("jmol", r"matter of law|\brule 50\b|\b50\(b\)"),
    ("r56", r"summary judg|\brule 56\b|\b56\([a-h]\)"),
    ("limine", r"limine"),
    ("daubert", r"daubert|\b702\b|exclu\w*|(?:strike|limit)\w* .{0,40}expert"),
    ("admit", r"\badmi(?:t|ssion)\b"),
    ("strike", r"\bstrike|12\(f\)"),
    ("injunction", r"injunct|restraining order|\bTRO\b"),
    ("recon", r"reconsider|\balter\b|59\(e\)|54\(b\)|60\(b\)|relief from (?:a |the |final )*(?:judgment|order)|\bvacate|set aside|\brevis"),
    ("transfer", r"\btransfer|1404|1406|change (?:of )?venue"),
    ("fsc", r"forum[- ]selection"),
    ("fnc", r"non conveniens"),
    ("amend", r"\bamend|supplement\w* (?:the |its |his |her |their )?(?:complaint|pleading|petition)|15\(a\)"),
    ("compel", r"\bcompel"),
    ("protective", r"protective|\bquash|26\(c\)"),
    ("stay", r"\bstay"),
    ("default", r"default"),
    ("fees", r"\bfees\b|\bcosts\b|\b1988\b"),
    ("sanctions", r"sanction|\brule 11\b|spoliat|1927|contempt"),
    ("intervene", r"interven"),
    ("r41b", r"prosecut|41\(b\)"),
    ("r12", r"dismiss|judgment on the pleadings|\b12\([b-e]\)|more definite"),
    ("r16b4", r"scheduling order|deadline|16\(b\)|\bcontinu|extension of time|\bextend"),
)]
R12_GROUNDS = [(tag, re.compile(rx, re.I)) for tag, rx in (
    ("r12b1", r"subject[- ]matter|12\(b\)\(1\)|standing|\bmoot"),
    ("r12b2", r"personal jurisdiction|12\(b\)\(2\)"),
    ("r12b3", r"venue|12\(b\)\(3\)"),
    ("r12b5", r"service|process|12\(b\)\([45]\)"),
    ("r12b6", r"fail\w* to state|12\(b\)\(6\)|\bplausib"),
    ("r12c", r"pleadings|12\(c\)"),
    ("r12e", r"more definite|12\(e\)"),
)]
# a standard's own motion: the tags a motion it states the standard for carries ("r12" is a motion to dismiss whose
# name states no ground); a standard without an entry (qualified immunity, abstention) is read for no motion
TOPIC_ACCEPT = {
    "r12b6": {"r12", "r12b6"}, "r9b": {"r12", "r12b6"}, "r12b1": {"r12", "r12b1"}, "r12b2": {"r12", "r12b2"},
    "r12b3": {"r12", "r12b3", "transfer"}, "r12b5": {"r12", "r12b5"}, "r12c": {"r12", "r12c"}, "r12e": {"r12e"},
    "r12f": {"strike"}, "r56": {"r56"}, "r56d": {"r56"}, "remand": {"remand"}, "joinder": {"remand", "amend"},
    "arbitration": {"arbitration", "stay", "r12", "r12b1", "r12b3", "r12b6"}, "daubert": {"daubert", "limine"}, "limine": {"limine", "daubert", "admit"},
    "injunction": {"injunction"},
    "recon": {"recon"}, "r59e": {"recon"}, "r60b": {"recon"}, "amend": {"amend"}, "r16b4": {"r16b4", "amend"},
    "transfer": {"transfer"}, "fsc": {"fsc", "transfer", "r12", "r12b3"}, "fnc": {"fnc", "r12", "r12b3"},
    "stay": {"stay"}, "stayappeal": {"stay"}, "staydisc": {"stay"}, "default": {"default"}, "fees": {"fees"},
    "compel": {"compel"}, "protective": {"protective"}, "newtrial": {"newtrial"}, "jmol": {"jmol"},
    "classcert": {"classcert"}, "flsa": {"classcert"}, "mjreview": {"mjreview"}, "rrreview": {"rrreview"},
    "sanctions": {"sanctions"}, "spoliation": {"sanctions", "admit"}, "r37b": {"sanctions", "compel"}, "s1927": {"sanctions"},
    "r41b": {"r41b"}, "intervene": {"intervene"}, "interlocutory": {"interlocutory"},
}
_ALT_BEFORE = re.compile(r"(?:\bor\b|\band\b|alternativ\w*|,|/)\W*$", re.I)


def motion_tags(name):
    """The tags of a motion's name, read in its own words: a motion named as another's object ("Motion to Strike
    Plaintiff's Motion for Summary Judgment", "Motion for Leave to File a Reply in Support of Motion to Dismiss") does
    not tag it; an alternative ("Motion to Dismiss or, Alternatively, Motion to Transfer") does."""
    n = (name or "").replace("\u2019", "'")
    end = len(n)
    for m in list(re.finditer(r"\bmotion\b", n, re.I))[1:]:
        if not _ALT_BEFORE.search(n[:m.start()]):
            end = m.start()
            break
    head = n[:end]
    tags = {t for t, rx in MOTION_TAGS if rx.search(head)}
    if "r41b" in tags or re.search(r"voluntar|41\(a\)", head, re.I):
        tags.discard("r12")                      # a Rule 41 motion filed as a motion to dismiss
    if "r16b4" in tags:
        tags.discard("daubert")                  # "Motion to Extend Expert Deadlines"
    if "arbitration" in tags:
        tags.discard("recon")                    # "Motion to Vacate Arbitration Award"
    if "r12" in tags:
        grounds = {g for g, rx in R12_GROUNDS if rx.search(head)}
        if re.search(r"jurisdiction", head, re.I) and not grounds & {"r12b1", "r12b2"}:
            grounds |= {"r12b1", "r12b2"}        # CM/ECF's "Motion to Dismiss for Lack of Jurisdiction" names neither
        if grounds:
            tags = (tags - {"r12"}) | grounds
    return tags


_MOTION_SOURCES = {}


def motion_sources():
    """The Written Opinions Report's rows and the feed's motions, by (case, doc), read once."""
    if not _MOTION_SOURCES:
        import import_written_opinions as iw
        _MOTION_SOURCES["wo"] = iw.load_rows(DATA)
        try:
            feed = json.loads((DATA / "motions.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            feed = []
        _MOTION_SOURCES["feed"] = {(m.get("case"), str(m.get("doc"))): m.get("event") or "" for m in feed if isinstance(m, dict)}
    return _MOTION_SOURCES["wo"], _MOTION_SOURCES["feed"]


def motion_names(row, docs):
    """{docket number: name} for the motions `docs` a ruling decides, from the first source that names each."""
    import outcome_text as ot
    wo, feed = motion_sources()
    case, doc = row["case"], str(row["doc"])
    w = wo.get((case, doc)) or {}
    names = {str(m["doc"]): m.get("name") or "" for m in w.get("motions") or [] if m.get("doc")}
    names = {d: n for d, n in names.items() if n}
    for src, body in (("docket", w.get("text") or ""), ("order", None)):
        if all(names.get(d) for d in docs):
            break
        if body is None:
            p = text_path(row)
            body = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
        if body:
            for d, _v, words in ot.per_motion(body, row.get("event") or "", src, doc):
                n = ot.motion_name(words)
                if n and not names.get(d):
                    names[d] = n
    for d in docs:
        if not names.get(d) and feed.get((case, d)):
            names[d] = feed[(case, d)]
    return names


def text_outcome(row):
    """The outcome a ruling without an outcome row states in its own decree, read by outcome_text.read_ruling() from its
    text, when the decree names the motion it decides by its record number; else "". Daigle v. Universal AdCom
    (2:25-cv-02147 doc 34), filed as "Order Remanding Case to State Court, Terminate Motions", has no outcome on file;
    its decree reads "IT IS ORDERED that Daigle's Motion to Remand (R. Doc. 20) is GRANTED". Motions decided different
    ways read "mixed": the file does not carry each motion's outcome for such a ruling."""
    import outcome_text as ot
    p = text_path(row)
    if row.get("rr") or not p.exists():
        return ""
    r = ot.read_ruling(p.read_text(encoding="utf-8", errors="replace"), row.get("event") or "", int(row.get("r12") or 0),
                       int(row.get("r56") or 0), "order", str(row["doc"]))
    if not r.get("counted"):
        return ""
    kinds = {v.split("_")[0] for _d, v, _w in r.get("readings") or [] if v and not v.startswith("moot")}
    return "mixed" if len(kinds) > 1 else (r.get("outcome") or "")      # D.R. Horton v. Hutchinson, 2:26-cv-00083 doc 32


def topic_outcome(row, o, topic):
    """The outcome of the motions of `topic`'s kind that a ruling decides, by its outcome row `o`: None when the row
    reads one motion, the standard is read for no motion, or a motion is not named; "" when every motion the ruling
    decides is named, of a known kind, and none of the standard's kind (Plaquemines Parish v. Helis Oil & Gas, 2:18-cv-05260
    doc 62, decided motions to remand, and its section on a stay is not a stay granted)."""
    import outcome_text as ot
    accept = TOPIC_ACCEPT.get(topic)
    pairs = [(str(d), v) for d, v in (o.get("motions") or []) if d]
    if not accept:
        return None
    if len(pairs) < 2:
        return one_motion_outcome(row, o, topic, accept)
    names = motion_names(row, [d for d, _v in pairs])
    if not all(names.get(d) for d, _v in pairs):
        return None
    tags = {d: motion_tags(names[d]) for d, _v in pairs}
    mine = [v for d, v in pairs if tags[d] & accept]
    if mine:
        return ot.combine(mine, len(mine) == 1)
    return "" if all(tags.values()) else None


# Words that leave a motion in limine possibly a Daubert motion: an expert, Daubert, Rule 702, or any witness's testimony,
# opinion, or report ("to Exclude the Testimony of Dr. Smith").
EXPERT_WORDS_RE = re.compile(r"\bexperts?\b|\bdaubert\b|\b702\b|\btestimony\b|\bwitness(?:es)?\b|\bdr\.|\bopinions?\b|\breports?\b", re.I)
LIMINE_OBJECT_RE = re.compile(r"\bmotions?\s+in\s+limine\b\s*(?:no\.?\s*\d+\s*)?(?:to|regarding|concerning|re:?|for|on)\b", re.I)
BEFORE_COURT_RE = re.compile(r"(?:before|pending\s+before)\s+the\s+court\s+(?:is|are)\b", re.I)


# Kinds that CM/ECF's motion names do not tell apart: a "Motion to Dismiss for Failure to State a Claim" is the event for
# a motion under any part of Rule 12(b), a Rule 12(e) or a Rule 41(b) request; a "Motion for New Trial" is often a Rule 59(e)
# motion, and a "Motion for Reconsideration" often asks in the alternative to certify an interlocutory appeal. A motion
# of a near kind leaves the ruling's outcome in place.
NEAR_KINDS = ({"r12", "r12b1", "r12b2", "r12b3", "r12b5", "r12b6", "r12c", "r12e", "r41b"}, {"recon", "newtrial", "interlocutory"})


def one_motion_outcome(row, o, topic, accept):
    """The outcome on `topic` of a ruling whose outcome row reads one motion: "" when the motion's name is of a known kind
    and none of the standard's, or when the standard is a Daubert standard and the motion is a motion in limine whose own
    words in the ruling's opening name no expert (Asante-Chioke v. Dowdle, 2:22-cv-04587 doc 251, granted a "Motion in
    Limine to Exclude (1) All References to A 'Business District' ... and (2) All Post-Shooting Evidence of Alleged
    Suicidal Ideations" and recites the judge's Rule 702 standard); None otherwise (the ruling's outcome stands)."""
    if not o.get("outcome"):
        return None
    d = str(o.get("motion_doc") or "")
    if not d:
        wo, _feed = motion_sources()
        ms = [m for m in (wo.get((row["case"], str(row["doc"]))) or {}).get("motions") or [] if m.get("doc")]
        d = str(ms[0]["doc"]) if len(ms) == 1 else ""
    if not d:
        return None
    name = motion_names(row, [d]).get(d) or ""
    tags = motion_tags(name)
    if not tags:
        return None
    if not tags & accept:
        return None if any(tags & f and accept & f for f in NEAR_KINDS) else ""
    if topic == "daubert" and tags & accept == {"limine"} and not EXPERT_WORDS_RE.search(name):
        words = opening_words(row, d)
        if words and LIMINE_OBJECT_RE.search(words) and not EXPERT_WORDS_RE.search(words):
            return ""
    return None


def opening_words(row, doc):
    """The words of the ruling's opening sentence that name motion `doc`: from "Before the Court is" to the motion's
    record cite ("(Rec. Doc. 203)"), within the first 4,000 characters; "" when the opening does not cite it."""
    p = text_path(row)
    if not p.exists():
        return ""
    head = p.read_text(encoding="utf-8", errors="replace")[:4000]
    cite = re.search(r"\b(?:R(?:ec)?\.?\s*Docs?\.?|Doc(?:ument)?\.?|ECF)\s*(?:No\.?\s*)?%s\b" % re.escape(str(doc)), head, re.I)
    if not cite:
        return ""
    starts = [m.start() for m in BEFORE_COURT_RE.finditer(head, 0, cite.start())]
    return re.sub(r"\s+", " ", head[starts[-1]:cite.start()]) if starts else ""


HIST_TEXT_RE = re.compile(r"^\s?,\s?(appeal\sdismissed|report\sand\srecommendation\sadopted|modified\son\sreh[\u2019']g(?:\son\sother\sgrounds)?)\s?,?\s?$")


def history_tails(out):
    """Subsequent history the reader left as words between two citations (", appeal dismissed", ", report and
    recommendation adopted", ", modified on reh\u2019g on other grounds, ") as the first citation's history, so the
    phrase prints in italics with its comma (rule 10.7, T8): "Windecker v. Hang Wei, No. 1:18-CV-00898-LY, 2020 WL
    248689, at *1 (W.D. Tex. Jan. 16, 2020), report and recommendation adopted, No. 1:18-CV-898-LY, 2020 WL 10058228
    (W.D. Tex. Jan. 31, 2020)", where the draft read "adoptedNo.". The later citation has no signal."""
    i = 1
    while i + 1 < len(out):
        a, t, b = out[i - 1], out[i], out[i + 1]
        m = HIST_TEXT_RE.match(t) if isinstance(t, str) else None
        if (m and isinstance(a, dict) and a.get("c") is not None and isinstance(b, dict) and b.get("c") is not None
                and not b.get("sig")):
            h = {k: v for k, v in b.items() if k != "in"}
            a["tail"] = list(a.get("tail") or []) + [{"rel": m.group(1), "c": [h], "h": 1}]
            del out[i:i + 2]
            continue
        i += 1
    return out


SENTENCE_END_RE = re.compile(r"([.?!])(\s*)$")


def quote_balance(u):
    """The double quotation marks a unit's text opens and does not close (its citations aside)."""
    t = "".join(x for x in u["s"] if isinstance(x, str))
    return t.count("\u201c") - t.count("\u201d")


def close_quotes(units):
    """A quotation the judge opens and does not close closes at the end of its sentence (rule 5.2: Judge Vitter's
    "Reconsideration under Rule 59(e) has been described as an \u201cextreme remedy\u201d which \u201cshould be used sparingly."
    in her Rule 54(b) rulings, where the ruling lacks the closing mark): the text that ends the unit's sentence, its
    last text before a citation sentence or the unit's end. Not when the unit after it opens with a closing mark (a
    quotation of two sentences), nor in a block quotation."""
    for k, u in enumerate(units):
        if u.get("block") or quote_balance(u) != 1:
            continue
        if k + 1 < len(units) and quote_balance(units[k + 1]) < 0:
            continue
        segs = u["s"]
        last = max(i for i, x in enumerate(segs) if isinstance(x, str) and "\u201c" in x)
        t = segs[last]
        if "\u201d" in t[t.rindex("\u201c"):]:
            continue
        nxt = segs[last + 1] if last + 1 < len(segs) else None
        if nxt is not None and not (isinstance(nxt, dict) and not nxt.get("in")):
            continue
        m = SENTENCE_END_RE.search(t)
        if m:
            segs[last] = t[:m.start()] + m.group(1) + "\u201d" + m.group(2)
    return units


NESTED_REVERSED_RE = re.compile(r"‘“([^“”‘’]{1,2000})”’")
STRAY_CLOSE_RE = re.compile(r"^\s?(\))(?=[.;,]|\s*$)")
QUOTE_SLIP_RE = re.compile(r"(?<=[A-Za-z0-9\]\)])(?<!\[[.,;:?!]\])\u201d(\s*)$")    # not "[.]\u201d", the judge's own period


def quote_period(out):
    """A unit's segments with the period put back where the judge's quotation ends a sentence without one before a
    citation sentence ("only a scintilla of evidence\u201d Freeman v. Tex. Dep\u2019t of Crim. Just., 369 F.3d 854, 860 (5th Cir.
    2004)." -> "evidence.\u201d Freeman ..."; rules 1.1 and 5.1(b)): the citation, or the string of citations it begins,
    is followed by the unit's end or a period, and has no signal or a capitalized one. The reader took such a
    citation for one inside the sentence ("in"); with the period it begins a citation sentence.

    Two slips of the judge's text go too: nested quotation marks written the wrong way round (rule 5.2(e): double
    outside, single inside; Judge Papillion's "‘“the district court has somewhat greater discretion ...”’"),
    and a closing parenthesis after a citation that nothing before it opened ("(quoting Anderson, 477 U.S. at
    255))." in Fleming's citation, copied from Grant, No. 22-66, R. Doc. 57, n.35)."""
    opened = 0
    for i, t in enumerate(out):
        if not isinstance(t, str):
            continue
        t = NESTED_REVERSED_RE.sub(lambda m: "“‘" + m.group(1) + "’”", t)
        if i and isinstance(out[i - 1], dict) and ("c" in out[i - 1] or "lit" in out[i - 1]):
            m = STRAY_CLOSE_RE.match(t)
            if m and opened <= 0:
                t = t[:m.start(1)] + t[m.end(1):]
        opened += t.count("(") - t.count(")")
        out[i] = t
    for i in range(len(out) - 1):
        t, c = out[i], out[i + 1]
        if not (isinstance(t, str) and isinstance(c, dict) and (c.get("c") is not None or "lit" in c)):
            continue
        if (c.get("sig") or "")[:1].islower() or not QUOTE_SLIP_RE.search(t):
            continue
        j = i + 1
        while j < len(out) and (isinstance(out[j], dict) or (isinstance(out[j], str) and out[j].strip() == ";")):
            j += 1
        if j >= len(out) or (isinstance(out[j], str) and out[j].lstrip()[:1] == "."):
            out[i] = QUOTE_SLIP_RE.sub(lambda m: ".\u201d" + m.group(1), t)
            c.pop("in", None)
    return out


class Writer:
    """One judge's file: the authority and ruling tables and the segments with their keys turned into numbers."""

    def __init__(self, code, name, rulings_by_rid, wl, outcomes, names=None, captions=None):
        self.code, self.name = code, name
        self.auth, self.auth_ix = [], {}
        self.rulings, self.rul_ix = [], {}
        self.by_rid, self.wl, self.oc = rulings_by_rid, wl, outcomes
        self.names = names or {}           # authority key -> Counter of the names the judge writes for it
        self.captions = captions or {}     # ruling -> its caption lines
        self.titles = {}                   # U.S.C. section -> Counter of the titles the judge's rulings give it

    def a(self, key):
        i = self.auth_ix.get(key)
        if i is None:
            rec = sc.authority(key, names=self.names.get(key))
            i = self.auth_ix[key] = len(self.auth)
            self.auth.append({"k": rec["k"], "n": rec["n"], "s": rec["s"], "p": rec["p"], "d": rec["d"]})
            if rec.get("t"):
                self.auth[-1]["t"] = rec["t"]          # the name in a textual sentence (rule 10.2.1(c))
        return i

    def r(self, rid):
        i = self.rul_ix.get(rid)
        if i is None:
            row = self.by_rid[rid]
            text, whole = named(row.get("title") or "", self.captions.get(rid))
            text = own_case(text, rid, self.captions.get(rid))
            name, short = sc.bluebook_name(text, whole=whole)
            name, short = (TRAIL_PUNCT_RE.sub("", x or "") for x in (name, short))     # "Servs. :" in a PACER title
            o = self.oc.get((row["case"], str(row["doc"]))) or {}
            oc = o.get("outcome") or ("" if o else text_outcome(row))
            i = self.rul_ix[rid] = len(self.rulings)
            self.rulings.append({"case": row["case"], "doc": str(row["doc"]), "date": row["date"], "name": name or row.get("title") or row["case"],
                                 "short": short or name, "no": sc.docket_no(row["case"]), "wl": self.wl.get((row["case"], row["date"]), ""),
                                 "oc": oc, "pdf": row.get("pdf") or "", "pages": int(row.get("pages") or 0)})
        return i

    def topic_outcomes(self, topics):
        """Each ruling's outcome on the standards it is cited or listed for, where the motions of that standard's kind
        have another outcome than the ruling's row: "ocs" {standard: outcome}, "" when the ruling decided no motion of
        that kind. The site's own-cite choice (stdChooseOwn) reads ocs[standard] before oc."""
        want = collections.defaultdict(set)
        for key, T in topics.items():
            for u in [u for p in T["paras"] for u in p["u"]] + [u for e in T["extra"] for u in e["u"]]:
                if u.get("own"):
                    for ri, _page in u.get("src") or []:
                        want[ri].add(key)
            for ri in T.get("recent") or []:
                want[ri].add(key)
        for ri in sorted(want):
            R = self.rulings[ri]
            rid = R["case"] + "|" + R["doc"]
            o = self.oc.get((R["case"], R["doc"])) or {}
            ocs = {}
            for key in sorted(want[ri]):
                v = topic_outcome(self.by_rid[rid], o, key)
                if v is not None and v != R["oc"]:
                    ocs[key] = v
            if ocs:
                R["ocs"] = ocs

    def segs(self, segs, unit=True):
        out = []
        for s in segs:
            if isinstance(s, str):
                s = typographic(tidy(s))
                if out and isinstance(out[-1], str):
                    out[-1] += s
                else:
                    out.append(s)
                continue
            out.append(self.seg(s))
        return quote_period(history_tails(out)) if unit else out

    def seg(self, s):
        if "rec" in s:
            return {"rec": s["rec"]}
        if "lit" in s:
            d = {"lit": statute_title(s["lit"], self.titles), "sig": s.get("sig") or ""}
            if s.get("tail"):
                d["tail"] = self.tails(s["tail"])
            return d
        if s.get("c") is None:
            return {"c": None, "amb": True, "raw": s.get("raw") or ""}
        d = {"c": self.a(s["c"]), "pin": s.get("pin") or "", "sig": s.get("sig") or ""}
        if s.get("tail"):
            d["tail"] = self.tails(s["tail"])
        if s.get("in"):
            d["in"] = 1
            if s.get("tx"):
                d["tx"] = 1               # the case name is part of the textual sentence: its textual form
        if s.get("add"):
            d["add"] = 1                  # a "see also" the drafter added from the judge's other sentences on the rule
        if s.get("nn"):
            d["nn"] = 1                   # subsequent history under the cited case's own name: no name (rule 10.7.2)
        return d

    def tails(self, tails):
        out = []
        for tl in tails:
            if isinstance(tl, str):
                out.append(tl)
            elif "x" in tl:
                out.append({"x": self.segs(tl["x"], unit=False)})
            elif "rel" in tl:
                d = {"rel": tl["rel"], "c": [self.seg(c) for c in tl.get("c") or []]}
                if tl.get("h"):
                    d["h"] = 1
                out.append(d)
        return out


STATUTE_RE = re.compile(r"^(\d{1,2}) U\.S\.C\. §§? ?(\d+[a-z]?)")


def statute_titles(blocks_by_topic):
    """The titles of the United States Code the judge's rulings give each section: {section: Counter(title -> rulings)}."""
    out = collections.defaultdict(collections.Counter)
    for blocks in blocks_by_topic:
        seen = collections.defaultdict(set)
        for b in blocks:
            for u in b["units"]:
                for x in _walk(u["segs"]):
                    m = STATUTE_RE.match(x.get("lit") or "") if isinstance(x, dict) else None
                    if m:
                        seen[b["rid"]].add((m.group(2), m.group(1)))
        for rid, pairs in seen.items():
            for sec, title in pairs:
                out[sec][title] += 1
    return out


def statute_title(lit, titles):
    """A statute cited under a title its section does not belong to, by the judge's other rulings: "23 U.S.C. § 1332"
    in one wording of Judge Guidry's remand standard, where the judge's rulings give 28 U.S.C. § 1332 (title 23 is
    Highways). The title the judge's rulings give the section STATUTE_SHARE times as often, in STATUTE_MIN rulings at
    least, replaces one given in at most two rulings."""
    m = STATUTE_RE.match(lit)
    if not m or not titles:
        return lit
    cnt = titles.get(m.group(2))
    if not cnt:
        return lit
    best, n = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    have = cnt.get(m.group(1), 0)
    if best != m.group(1) and n >= STATUTE_MIN and n >= STATUTE_SHARE * max(have, 1) and have <= 2:
        return best + lit[len(m.group(1)):]
    return lit


STATUTE_MIN = 3
STATUTE_SHARE = 3


LATE_SIGNALS = {"cf.", "but see", "but cf.", "see generally", "compare", "contra"}


def signal_at_end(segs):
    """The signal in force at the end of a unit's last citation sentence ("" for none)."""
    for seg in reversed(segs):
        if isinstance(seg, str):
            if seg.strip(" ;,"):
                return ""
            continue
        if "c" in seg or "lit" in seg:
            if seg.get("sig"):
                return seg["sig"].lower()
    return ""


def cite_rank(key):
    """The order of authorities within one signal (rule 1.4): the Supreme Court, then the courts of appeals, then
    other courts; within a court, the newest first."""
    a = sc.authority(key)
    k, p = a.get("k") or "", a.get("p") or ""
    court = 0 if re.search(r"\bU\.S\.|S\. ?Ct\.", k) and not re.search(r"\bCir\.|\bD\.|\bBankr\.", p) else 1 if re.search(r"\bCir\.", p) else 2
    year = re.findall(r"(?:19|20)\d\d", p + " " + (a.get("d") or ""))
    return (court, -int(year[-1]) if year else 0)


def with_seealso(segs, adds):
    """A unit's segments with "see also" citations joined to its last citation sentence, before the final period (a
    citation sentence of their own when the unit ends in text or in a signal that comes after "see also")."""
    if not adds:
        return segs
    segs = list(segs)
    tail = ""
    if segs and isinstance(segs[-1], str) and segs[-1].rstrip().endswith("."):
        tail = segs.pop()
        body = tail.rstrip()[:-1]
        if body:
            segs.append(body)
        tail = tail[len(body):]
    ends_cite = bool(segs) and isinstance(segs[-1], dict)
    sig = signal_at_end(segs) if ends_cite else ""
    if ends_cite and sig not in LATE_SIGNALS:
        out = segs
        for k, a in enumerate(adds):
            out.append("; ")
            out.append(dict(a, sig="" if (k or sig == "see also") else "See also", add=1))
    else:
        out = segs + [(tail.rstrip() or ".") + " " if tail or ends_cite else " "]
        for k, a in enumerate(adds):
            if k:
                out.append("; ")
            out.append(dict(a, sig="" if k else "See also", add=1))
    out.append(".")
    return out


def unit_json(W, st, g, own=False, adds=None, strip=False):
    holders = st.holders(g)
    if not holders:
        bi, ui = st.version[g]
        holders = [(st.blocks[bi]["rid"], st.unit((bi, ui))["page"])]
    src = [[W.r(rid), page] for rid, page in holders[:SRC_MAX]]
    bi, ui = st.version[g]
    u = st.unit((bi, ui))
    segs = strip_connective(u["segs"]) if strip else u["segs"]
    segs = id_consensus(st, g, fill_pins(st, g, segs))
    segs = with_seealso(segs, adds)
    d = {"s": W.segs(segs), "n": max(st.sup[g], len(holders)), "src": src, "lean": lean_of(st.topic, prop_text(u["segs"]))}
    if own and src:
        d["own"] = 1
    if u.get("block"):
        d["block"] = 1               # a block quotation (the reader's): indented, without quotation marks around it
    if u.get("stale"):
        d["stale"] = "702"           # quotes Rule 702 as it read before Dec. 1, 2023; the judge's rulings do not quote the amended rule
        if OLD_702_VERBATIM_RE.search(u["text"]):
            # the judge's quotation of the rule itself: the rule's current text, a block quotation cited to the rule,
            # marked "cur" (not the judge's words); a paraphrase of the rule stays the judge's, marked "stale"
            d["s"] = W.segs([lead_702(u["text"]) + " \u201c" + CURRENT_702 + "\u201d ", {"lit": "Fed. R. Evid. 702", "sig": ""}, "."])
            d["cur"], d["block"], d["lean"] = 1, 1, ""
            d.pop("own", None)
    return d


CLOSE_QUOTE_RE = re.compile(r"[\u201d\u2019\"]\)?[.,;]?\s*$")


def fill_pins(st, g, segs):
    """A quotation cited without a page takes the page the judge's other copies of the sentence give it."""
    out = list(segs)
    for k, seg in enumerate(out):
        if not (isinstance(seg, dict) and seg.get("c") and not (seg.get("pin") or "").strip() and seg.get("f") != "I"):
            continue
        before = "".join(x for x in out[:k] if isinstance(x, str))
        if not CLOSE_QUOTE_RE.search(before):
            continue
        pins = collections.Counter()
        for m in st.groups[g]["members"]:
            for x in st.unit(m)["segs"]:
                if isinstance(x, dict) and x.get("c") == seg["c"] and (x.get("pin") or "").strip():
                    pins[x["pin"]] += 1
        if pins:
            out[k] = dict(seg, pin=sorted(pins.items(), key=lambda kv: (-kv[1], kv[0]))[0][0])
    return vote_pins(st, g, out)


def pin_votes(st, members, key, ids=False):
    """The page each ruling of `members` gives authority `key` at its first citation there (an Id. with `ids`, else
    not an Id.), one vote for each set of copies, its newest copy's page: {page: [votes, place of the newest ruling
    giving it]}."""
    by_rep = {}
    for bi, ui in members:
        rid = st.blocks[bi]["rid"]
        rep = st.copy[rid]
        if rep in by_rep:
            continue
        x = next((x for x in st.blocks[bi]["units"][ui]["segs"]
                  if isinstance(x, dict) and x.get("c") == key and (x.get("f") == "I") == ids), None)
        if x is not None and (x.get("pin") or "").strip():
            by_rep[rep] = (x["pin"].strip(), st.place[rid])
    votes = {}
    for pin, place in by_rep.values():
        v = votes.setdefault(pin, [0, place])
        v[0] += 1
        v[1] = min(v[1], place)
    return votes


WL_KEY_RE = re.compile(r"^\d{4} WL \d+$")


def reported(st, members, segs):
    """A Westlaw citation the group's other rulings give in a reporter: the reporter, at the page most of them give
    (rule 10.3.1). Judge Milazzo's current Rule 54(b) rulings cite Austin v. Kroger Tex., L.P., 2017 WL 1379453, at *9;
    her 2022 rulings stating the same sentences cite 864 F.3d 326, 336 and, for the Id. after it, 337. The reporter
    citation is the same decision when the authority table gives both the same name, court, and year."""
    for k, seg in enumerate(segs):
        if not (isinstance(seg, dict) and seg.get("c") and WL_KEY_RE.match(seg["c"])):
            continue
        a = sc.authority(seg["c"])
        twins = set()
        for bi, ui in members:
            for x in st.blocks[bi]["units"][ui]["segs"]:
                c = x.get("c") if isinstance(x, dict) else None
                if c and c != seg["c"] and not WL_KEY_RE.match(c):
                    b = sc.authority(c)
                    if b.get("n") == a.get("n") and b.get("p") == a.get("p") and a.get("n"):
                        twins.add(c)
        if len(twins) != 1:
            continue
        twin = twins.pop()
        votes = pin_votes(st, members, twin, ids=seg.get("f") == "I")
        if not votes:
            continue
        pin = sorted(votes.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))[0][0]
        segs[k] = {kk: v for kk, v in dict(seg, c=twin, pin=pin).items() if kk != "ip"}
        st.__dict__.setdefault("twins", {})[seg["c"]] = twin
    return segs


def same_decision(a, b):
    """Two keys of one decision: a Westlaw number and a reporter citation with the same name, court, and year."""
    if a == b or not (WL_KEY_RE.match(a or "") or WL_KEY_RE.match(b or "")):
        return a == b
    x, y = sc.authority(a), sc.authority(b)
    return bool(x.get("n")) and x.get("n") == y.get("n") and x.get("p") == y.get("p")


def vote_pins(st, g, segs):
    """Each citation of the draft's wording (not an Id.) takes the page most of the version's rulings give it, the
    newest ruling breaking a tie: Judge Vance's Rule 12(b)(6) standard cites Lormand "239, 244" in Davis v.
    Kirkpatrick and the other current rulings, and 232 in Scott alone. The version's rulings are the group's current
    rulings (all of its rulings when none is current)."""
    members = st.groups[g]["members"]
    out = reported(st, members, list(segs))
    cur = [m for m in members if st.copy[st.blocks[m[0]]["rid"]] in st.current]
    members = cur or members
    seen = set()
    for k, seg in enumerate(out):
        if not (isinstance(seg, dict) and seg.get("c") and seg.get("f") != "I") or seg["c"] in seen:
            continue
        seen.add(seg["c"])
        pin = (seg.get("pin") or "").strip()
        if not pin:
            continue
        votes = pin_votes(st, members, seg["c"])
        if not votes:
            continue
        top, (n, _place) = sorted(votes.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))[0]
        if top != pin:
            out[k] = dict(seg, pin=top)
    return out


def id_consensus(st, g, segs):
    """An Id. that the version's ruling resolves to another authority than most of the judge's copies of the sentence
    resolve it to takes theirs, with their page: in the remand standard of Judge Guidry, Jackson's "id." follows
    Ramming because Jackson dropped the sentence citing Frank before it, and Lewis and Bianchini resolve the same
    "id." to Frank, whose words these are. A copy votes when it cites as many authorities and its citation in the same
    place is an Id. too; copies of one text (the same opinion filed again) vote once; and the authority that wins must
    be the one a ruling the unit lists as holding the sentence (holders()) cites there, so that the draft's own
    citation holds it."""
    out = list(segs)
    held = {st.copy[rid] for rid, _p in st.holders(g)}
    at = [k for k, x in enumerate(out) if isinstance(x, dict) and "c" in x]
    for n, k in enumerate(at):
        seg = out[k]
        if seg.get("f") != "I" or not seg.get("c"):
            continue
        by_rep, pins = {}, collections.defaultdict(collections.Counter)
        for m in st.groups[g]["members"]:
            mc = [x for x in st.unit(m)["segs"] if isinstance(x, dict) and "c" in x]
            if len(mc) == len(at) and mc[n].get("f") == "I" and mc[n].get("c"):
                by_rep.setdefault(st.copy[st.blocks[m[0]]["rid"]], collections.Counter())[mc[n]["c"]] += 1
                pins[mc[n]["c"]][(mc[n].get("pin") or "").strip()] += 1
        votes, backed = collections.Counter(), set()
        for rep, cnt in by_rep.items():
            key = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            votes[key] += 1
            if rep in held:
                backed.add(key)
        if not votes:
            continue
        top, c = sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        if same_decision(top, seg["c"]):
            continue                     # a Westlaw citation that reported() gave in its reporter
        if top != seg["c"] and c > votes.get(seg["c"], 0) and top in backed:
            pin = sorted(pins[top].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            out[k] = dict(seg, c=top, pin=pin)
    return out


ORDINAL_RE = re.compile(r"^(First|Second|Third|Fourth|Fifth)(?:,\s+|\s+(?=[a-z“\"‘'(\[]))")
ORDINALS = {"First": 1, "Second": 2, "Third": 3, "Fourth": 4, "Fifth": 5}


def strips(st, order):
    """For each group of the draft, in order: whether its leading connective goes (the sentence before it in its
    source is not the one before it in the draft). An ordinal stays when the draft's next ordinal sentence is the next
    ordinal ("First, ..." and later "Second, ..."); a later ordinal goes when the draft does not state the one before
    it, and "First," goes when its source's "Second," sentence is not in the draft."""
    out, prev = [], None
    for g in order:
        out.append(st.before_in_source(g) != prev)
        prev = g

    def ordinal(unit):
        segs = unit["segs"]
        m = ORDINAL_RE.match(segs[0]) if segs and isinstance(segs[0], str) else None
        return ORDINALS[m.group(1)] if m else 0
    lead = [ordinal(st.unit(st.version[g])) if st.version[g] else 0 for g in order]
    idx = [i for i, k in enumerate(lead) if k]
    kept = set()
    for a, b in zip(idx, idx[1:]):
        if lead[b] == lead[a] + 1:
            out[a] = out[b] = False
            kept.update((a, b))
    drafted = set(order)
    for i in idx:
        if i in kept:
            continue
        if lead[i] > 1:
            out[i] = True
            continue
        bi, ui = st.version[order[i]]
        units = st.blocks[bi]["units"]
        if any(ordinal(units[k]) == 2 and units[k]["g"] not in drafted for k in range(ui + 1, len(units))):
            out[i] = True
    return out


def judge_names(blocks_by_topic):
    """authority key -> Counter of the names the judge writes for it in full citations, across every standard."""
    out = collections.defaultdict(collections.Counter)
    for blocks in blocks_by_topic:
        for b in blocks:
            for u in b["units"]:
                for seg in _walk(u["segs"]):
                    if seg.get("c") and seg.get("n"):
                        out[seg["c"]][seg["n"]] += 1
    return out


def read_all(log=print, t0=None):
    """Every district judge's standard blocks (all judges: the court-wide shares need them), the short names and
    authority records the citation reader learns from the corpus, and this court's Westlaw numbers."""
    t0 = t0 or time.time()
    judges = json.loads((DATA / "judges.json").read_text(encoding="utf-8"))
    try:
        mags = json.loads((DATA / "magistrates.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mags = {}
    rows = own_rulings(load_rows(), judges, mags)
    rows = [r for r in rows if text_path(r).exists()]
    log(f"{len(rows)} rulings with text")
    sc.short_names(TEXTS)
    log(f"short names read ({time.time() - t0:.0f} s)")
    wl = sc.wl_index(TEXTS, load_rows())
    log(f"{len(wl)} Westlaw numbers ({time.time() - t0:.0f} s)")
    per = collections.defaultdict(list)     # (judge, topic) -> blocks, newest first
    by_rid = {}
    rows.sort(key=lambda r: (r["date"], r["case"], str(r["doc"])), reverse=True)
    for k, r in enumerate(rows):
        rid = r["case"] + "|" + str(r["doc"])
        by_rid[rid] = r
        for b in read_ruling(r):
            b["rid"], b["date"] = rid, r["date"]
            per[(r["judge"], b["topic"])].append(b)
        if k and k % 1000 == 0:
            log(f"  {k} rulings read ({time.time() - t0:.0f} s)")
    log(f"blocks read ({time.time() - t0:.0f} s)")
    return judges, per, by_rid, wl


def build(judge=None, topic_only=None, out_dir=OUT, log=print, cache=None):
    t0 = time.time()
    if cache and Path(cache).exists():
        import pickle
        with open(cache, "rb") as f:
            judges, per, by_rid, wl, reg, alias, short = pickle.load(f)
        sc._REG.update(reg)
        sc._ALIAS.update(alias)
        sc.set_short_names(short)
        log(f"read the cache ({time.time() - t0:.0f} s)")
    else:
        judges, per, by_rid, wl = read_all(log, t0)
        if cache:
            import pickle
            with open(cache, "wb") as f:
                pickle.dump((judges, per, by_rid, wl, dict(sc._REG), dict(sc._ALIAS), dict(sc._SHORT)), f)
    outcomes = outcomes_by_ruling()
    COURT.clear()
    COURT["_per"] = per

    # court-wide: rulings per standard and the rulings citing each authority
    court_n = collections.Counter()
    court_auth = collections.defaultdict(collections.Counter)
    for (code, topic), blocks in per.items():
        seen = collections.defaultdict(set)
        for b in blocks:
            for u in b["units"]:
                seen[b["rid"]].update(u["keys"])
        court_n[topic] += len(seen)
        for keys in seen.values():
            court_auth[topic].update(keys)

    court_words(per)

    out_dir.mkdir(parents=True, exist_ok=True)
    built = dt.date.today().isoformat()
    index = {"v": VERSION, "built": built, "topics": [list(t) for t in TOPICS], "judges": {}}
    names = {j["code"]: j["name"] for j in judges}
    for blocks in per.values():
        mark_parties(blocks, by_rid)
    for j in judges:
        code = j["code"]
        if judge and code != judge:
            continue
        mine = [blocks for (c, _t), blocks in per.items() if c == code]
        captions = {b["rid"]: b.get("caption") for blocks in mine for b in blocks}
        W = Writer(code, names[code], by_rid, wl, outcomes, names=judge_names(mine), captions=captions)
        W.titles = statute_titles(mine)
        topics = {}
        for key, _label, _long in TOPICS:
            if topic_only and key != topic_only:
                continue
            blocks = per.get((code, key)) or []
            rids = []
            for b in blocks:
                if b["rid"] not in rids:
                    rids.append(b["rid"])
            if len(rids) < 2:
                continue
            st = Standard(key, blocks)
            paras, extras, auth_n, in_draft, seealso = assemble(st)
            if not paras:
                continue
            flat = [g for p in paras for g in p]
            # the judge's sections on the standard do not repeat: the draft is the newest section the judge wrote
            one = sum(1 for g in flat if st.sup[g] >= 2) < MIN_RECUR
            cut = dict(zip(flat, strips(st, flat)))
            P, owns = [], 0
            for p in paras:
                units, first = [], True
                for k, g in enumerate(p):
                    own = first and owns < OWN_MAX       # the paragraph's first unit in the judge's words
                    uj = unit_json(W, st, g, own=own, adds=seealso.get(g), strip=cut[g])
                    owns += 1 if uj.get("own") else 0
                    first = first and bool(uj.get("cur"))
                    units.append(uj)
                P.append({"u": close_quotes(units)})
            for wl_key, twin in getattr(st, "twins", {}).items():     # reported(): the draft cites the reporter
                in_draft.discard(wl_key)
                in_draft.add(twin)
            X = []
            for e in extras:
                ecut = strips(st, e["groups"])
                X.append({"key": e["key"], "label": e["label"], "after": e["after"], "n": e["n"],
                          "u": close_quotes([unit_json(W, st, g, strip=c) for g, c in zip(e["groups"], ecut)])})
            N = st.N
            A = []
            for akey, n in sorted(auth_n.items(), key=lambda kv: (-kv[1], kv[0]))[:AUTH_LIST]:
                A.append([W.a(akey), n, round(court_auth[key][akey] / court_n[key], 3) if court_n[key] else 0, 1 if akey in in_draft else 0])
            dates = sorted({by_rid[r]["date"] for r in rids})
            topics[key] = {"n": N, "since": dates[0], "latest": dates[-1], "paras": P, "extra": X, "auth": A,
                           "recent": [W.r(r) for r in st.reps[:RECENT_MAX]], "court": court_n[key]}
            if one:
                topics[key]["one"] = 1
            index["judges"].setdefault(code, {})[key] = [N, dates[-1]] + ([1] if one else [])
        W.topic_outcomes(topics)
        doc = {"v": VERSION, "judge": code, "name": names[code], "built": built, "auth": W.auth, "rulings": W.rulings, "topics": topics}
        changed = write_json(out_dir / f"{code}.json", doc)
        log(f"{code}: {len(topics)} standards{'' if changed else ', unchanged'} ({time.time() - t0:.0f} s)")
    if not (judge or topic_only):
        write_json(out_dir / "index.json", index)
    return index


def write_json(path, doc):
    """Write `doc` to `path` unless the file there says the same under another "built" date, so that a daily run
    that finds nothing new leaves the files as they are (and the workflow commits nothing). True when written."""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        if {k: v for k, v in old.items() if k != "built"} == {k: v for k, v in doc.items() if k != "built"}:
            return False
    except (OSError, ValueError):
        pass
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return True


def support_tag(u):
    """The --print tag before a unit: its support, or the Rule 702 marks ("cur": the rule's current text in place of
    the judge's quotation of the earlier text; "stale": the judge's sentence follows the earlier text)."""
    if u.get("cur"):
        return f"[Rule 702 as amended; the judge quotes the earlier text in {u['n']}] "
    return f"[{u['n']}{'; Rule 702 before Dec. 1, 2023' if u.get('stale') else ''}] "


def show(path, topic=None):
    """Print a judge file's drafts as plain text with the reference renderer: every optional paragraph in its place
    (marked "+"), each own cite as the site picks it for the moving side (choose_own())."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    auth, rul = d["auth"], d["rulings"]
    for key, T in d["topics"].items():
        if topic and key != topic:
            continue
        after = collections.defaultdict(list)
        for e in T["extra"]:
            after[e["after"]].append(e)
        layout = []                     # (label, n, units)
        for e in after.get(-1, []):
            layout.append((e["label"], e["n"], e["u"]))
        for i, p in enumerate(T["paras"]):
            layout.append(("", 0, p["u"]))
            for e in after.get(i, []):
                layout.append((e["label"], e["n"], e["u"]))
        flat = [u for _l, _n, us in layout for u in us]
        picks, used = {}, set()
        for i, u in enumerate(flat):
            if u.get("own") and u.get("src"):
                pick = sc.choose_own(u["src"], rul, "move", used, key)
                if pick:
                    used.add(pick[0])
                    picks[i] = pick

        def own(ui):
            if ui not in picks:
                return None
            ri, page = picks[ui]
            return sc.own_entry(rul[ri], page, judge=d["judge"])
        runs = sc.render([[u["s"] for u in us] for _l, _n, us in layout], auth, own=own)
        print(f"==== {d['name']} {key}: {T['n']} rulings, {T['since']} to {T['latest']}"
              + ("  [one ruling's section: the judge's sections on the standard do not repeat]" if T.get("one") else ""))
        for (label, n, us), p in zip(layout, runs):
            lead = f"   + {label} ({n}): " if label else "   "
            print(lead + " ".join(support_tag(u) + sc.plain(r) for r, u in zip(p, us)))
            print()
        print("   authorities: " + "; ".join(f"{auth[a]['s'] or auth[a]['n']} {n}{'*' if f else ''}" for a, n, _c, f in T["auth"][:10]))
        print()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--judge")
    ap.add_argument("--topic")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--print", dest="show", action="store_true", help="print the drafts of --judge (and --topic) without building")
    ap.add_argument("--cache", help="a pickle of the corpus reading, written on the first run and read after (development)")
    a = ap.parse_args(argv)
    if a.show:
        show(a.out / f"{a.judge}.json", a.topic)
        return 0
    build(a.judge, a.topic, a.out, cache=a.cache)
    return 0


if __name__ == "__main__":
    sys.exit(main())
