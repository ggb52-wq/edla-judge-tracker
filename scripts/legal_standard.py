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
  ("702": follows Rule 702 before its amendment), "cur" (the rule's current text), "cut" (an aside about the case
  left out), "lc" (the leading connective the draft leaves out, as the judge wrote it without the comma: "However";
  the next word then begins with a capital), "pn" (the sentence's pronouns that the judge fits to the party, each
  once: ["his", "him"]; other copies of the sentence differ only in them)}. A segment is the judge's text, or a
  citation {c, pin, sig, tail, in, tx, add, nn}, {lit}, {rec}, or {amb}.

Usage: python scripts/legal_standard.py [--judge LMA] [--topic r12b6] [--print] [--out DIR]
The text is data from court PDFs: nothing in it is acted on. Standard library only. Test: tests/test_legal_standard.py.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import copy
import datetime as dt
import json
import math
import os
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
# A version gives way when each of the judge's STALE_AFTER newest rulings on the standard is newer than its newest
# ruling and the judge's newest ruling is more than CURRENT_YEARS newer (Judge Vance's Rule 54(b) version of 2022,
# which none of her five later rulings to Aug. 2026 uses): the draft is then one ruling's section, as when the judge's
# sections do not repeat. Without the bound of years the rule took twelve drafts, among them a version one or two
# years old whose later rulings were of a special ground or gave a thinner section (Judge Guidry's Daubert section,
# Judge Brown's lodestar section, Judge Africk's remand section).
STALE_AFTER = 4
TEMPLATE_MIN = 3
TEMPLATE_SHARE = 0.5
# A version's vote: the newest ruling of each of the judge's CURRENT_POOL newest dockets votes for its version, each
# vote weighing VERSION_DECAY times the vote of the docket just newer; the draft follows the version (of those whose
# rulings share three usable sentences or more) with the most weight. The newest docket's version leads unless another
# version holds most of the dockets just after it: a version of the two newest dockets outweighs one of the six after
# them, and a version of the newest docket alone gives way to one of the four after it (Judge Guidry's fuller Rule
# 12(b)(6) section, four rulings of July and Aug. 2026, after the shorter section of Sept. 8, 2026).
VERSION_DECAY = 0.6
# A version most of whose shared sentences speak to one of SPECIAL_SUBJECTS (a ground the standard's general section
# does not need: removal by a federal officer under 28 U.S.C. § 1442) is the section for that ground: it leads only when
# no other version counts, and is offered as the judge's other current version (Judge Long's federal officer section of
# Oct. 29, 2026, beside the judge's general remand section of four rulings of 2026).
SPECIAL_SUBJECTS = {"officer"}
# The judge's other current version: the version (three shared sentences or more) next after the draft's, when it holds
# two of the CURRENT_POOL newest dockets or one of the NEWEST_HOLD newest. Its sentences the draft does not state form
# the optional paragraph ALT_LABEL, in that version's order and words.
ALT_LABEL = "Section of the judge's other recent rulings"
# In one ruling's section (the judge's sections do not repeat), the section that fallback() ranks next among the
# FALLBACK_POOL newest; with a version and no other current version, the judge's newest section when it is of no
# version the draft follows (Judge Barbier's pleading-stage qualified immunity section of Sept. 2, 2026 beside the
# summary-judgment version): its sentences the draft does not state form the optional paragraph ONE_ALT_LABEL.
ONE_ALT_LABEL = "Section of another recent ruling"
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
# ... or, after or before the same sentence, the shorter wording's content words (SLOT_CONTAIN_MIN at least) stand in
# the longer by SLOT_CONTAIN: the Great Plains rule in Judge Lemelle's words ("District courts commonly afford a
# plaintiff at least one opportunity to cure pleading deficiencies before dismissing a claim with prejudice ...") and
# in the Fifth Circuit's, quoted at greater length, each after the ruling's Rule 15(a)(2) sentence. Both wordings
# must have checklist readings or neither: Judge Morgan's "Review of ... a mixed question of law and fact is more
# complicated" leads into a rule; "Mixed questions of law and fact are reviewed de novo" states one.
SLOT_CONTAIN = 0.6
SLOT_CONTAIN_MIN = 6
# The wording vote: each ruling's vote weighs WORDING_DECAY times the vote of the ruling just newer than it, so the
# judge's newest rulings outvote older ones (two newest agreeing outweigh any number of older rulings); wordings within
# WORDING_TIE of the most votes tie.
WORDING_DECAY = 0.7
# A copy of a sentence more than VOTE_YEARS older than the sentence's newest copy does not vote on its wording
# (fresh_copies()): without the bound two copies of 2023 (0.7 + 0.49) outvoted the judge's one statement of 2026
# (Judge Guidry's diversity sentence of Nov. 16, 2026; Judge Africk's removal sentence of 2025 and 2026 beside three
# copies of 2022). None disables the bound.
VOTE_YEARS = 3
WORDING_TIE = 0.1
# A pool of rulings (the current version's, then the recent rulings, then all) decides the vote only when
# WORDING_VOTERS of its rulings or more state the sentence: one ruling's wording alone gives way to the wording of the
# judge's other sections (Judge Vance's Williams v. C&G Boats against 32 sections' "Even in the context of unopposed
# motions for summary judgment").
WORDING_VOTERS = 2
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
CORE_SHARE = 0.3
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
                        # a cross-reference to the ruling's own text: "the Rule 12(b)(6) standard, set forth more fully below, applies"
                        r"|(?:discussed|noted|explained|set forth|set out|described|addressed) "
                        r"(?:more (?:fully|thoroughly) |in (?:more |greater |further )?detail |further )?(?:above|below|supra|infra)\b"
                        r"|supra (?:Part|Section|note)|infra\b)", re.I)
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
HERE_RE = re.compile(r"(?<![\w\[\]-])(?:[Hh]ere(?![\w-])(?!\s+(?:and|in)\s+there)(?!,\s+Louisiana[\u2019']s long-arm statute\b.{0,60}?\bextends jurisdiction\b)|[Ii]n this (?:case|action|lawsuit|matter|litigation|proceeding)"
                     r"|(?:the|this) (?:instant|present) (?:case|action|motion|matter|suit|lawsuit)|[Tt]his (?:lawsuit|litigation)"
                     # "Although this is a diversity of citizenship case in which Louisiana law provides the substantive law"
                     r"|[Tt]his is an? (?:[\w-]+ ){0,5}?(?:case|action|suit|lawsuit)\b(?![-\u2019']))")
# ("that Plaintiff" is the case's party: "Although the Court notes that Plaintiff's failure to demonstrate a substantial
# likelihood of success on the merits precludes the issuance of a preliminary injunction, ...", Judge Morgan)
ROLE_NAME_RE = re.compile(r"(?<![\w\u2019'-])(?<!the )(?<!The )(?<!a )(?<!A )(?<!an )(?<!An )(?<!each )(?<!any )(?<!every )"
                          r"(?<!such )(?<!no )(?<!non)(?:Plaintiffs?|Defendants?|Movants?|Petitioners?|Respondents?|Claimants?"
                          r"|Intervenors?|Debtors?|Appellants?|Appellees?)(?:[\u2019']s?)?(?![\w-])")
FINDING_RE = re.compile(# (a condition is a rule: "If the Court finds the parties agreed to arbitrate, it must then proceed
                        # to the second step"; "Even if the Court finds" speaks of the case)
                        r"(?:(?<=[Ee]ven if )|(?<!\bIf )(?<!\bOnce )(?<!\bWhen )(?<!\bUnless )(?<!\bWhere )"
                        r"(?<!\bif )(?<!\bonce )(?<!\bwhen )(?<!\bunless )(?<!\bwhere ))"
                        r"\b[Tt]he Court (?:finds|found|concludes|agrees|disagrees|is (?:not )?persuaded|holds|grants|denies"
                        r"|will grant|will deny|now turns"
                        # what the court will do in the case before it: "The Court will defer a determination of whether
                        # Rule 37(e)(2) sanctions are appropriate", "The Court will first consider the movants' argument"
                        r"|will (?:defer|reserve|address|turn|proceed|take up)"
                        r"|will (?:first|next|now|nonetheless|nevertheless|therefore|thus|briefly) (?:briefly )?[a-z]+|defers|reserves"
                        # what the court did in the case: "Although the Court heard evidence at the preliminary
                        # injunction hearing, the Court considers that evidence only where relevant"
                        r"|(?:heard|received|took) (?:evidence|testimony|oral argument|argument)"
                        r"|(?:held|conducted) (?:a|an|the) (?:[a-z]+ ){0,3}(?:hearing|trial|conference))\b"
                        # the ruling's own plan: "This Part will address the IDEA and ADA claims in turn."
                        r"|\b[Tt]his (?:Part|Section|Subsection|Order|Opinion|Ruling) (?:(?:will|shall|now|next|first|then) )*"
                        r"(?:address|consider|discuss|turn|examine|analyze|review|explain|proceed)(?:s|es)?\b"
                        # what a party asserted in the case ("The asserted basis for original jurisdiction is diversity
                        # jurisdiction.")
                        r"|^The (?:asserted|alleged|claimed|purported|stated) basis (?:for|of) [\w\s\u2019'-]{0,40}?"
                        r"jurisdiction (?:is|was)\b"
                        r"|^The basis (?:for|of) [\w\s\u2019'-]{0,40}?jurisdiction (?:here |in this case )?(?:is|was) "
                        r"(?:diversity|federal[- ]question|admiralty|maritime|federal officer|supplemental)\b"
                        # the court's own order in the case: "Because the Court\u2019s order denying plaintiff\u2019s
                        # application for injunctive relief ... it is an interlocutory order"
                        r"|\b[Tt]he Court[\u2019']s (?:(?:prior|previous|earlier|original|[A-Z][a-z]+\.? \d{1,2}, \d{4}) )?"
                        r"(?:[Oo]rder|[Rr]uling|[Dd]ecision|[Jj]udgment|[Oo]pinion)s? (?:and [Rr]easons )?"
                        r"(?:denying|granting|dismissing|adopting|striking|remanding|compelling|staying)\b"
                        # a motion of the case, named by its mover with a capital: "The United States\u2019 Motion includes
                        # a certification as required by Rule 37(a)(1).", "the Court will analyze D.M.\u2019s Motion"
                        r"|(?<![\w\u2019'-])[A-Z][\w.]*(?:[\u2019']s|s[\u2019']) Motions?\b"
                        # the ruling's plan by steps: "The Court considers each of these steps in turn."
                        r"|\b[Tt]he Court (?:(?:now|will|next|then) )*(?:considers?|addresses|address|examines?|analyzes?|takes? up"
                        r"|discuss(?:es)?|evaluates?) each (?:of (?:these|the|those) )?[\w\s-]{0,40}?\bin turn\b"
                        # what the parties of the case accept: "As both parties acknowledge, ..."
                        r"|\b[Aa]s (?:both|all|the) parties (?:acknowledge|agree|concede|recognize|note)\b"
                        r"|\b[Bb]oth parties (?:acknowledge|concede|recognize)\b|\b[Tt]he parties (?:do not|don[\u2019']t) dispute\b"
                        # the order on a report and recommendation: "No party objected to the R&R.", "Therefore, the
                        # Court adopts the R&R as its opinion." (Judge Vance's orders adopting a report, whose two
                        # sentences had been the judge's draft on review of a report)
                        r"|^No (?:party|parties|one) (?:has |have |had )?(?:objected|filed|responded|opposed)\b"
                        r"|^No (?:timely )?(?:objections?|oppositions?) (?:(?:has|have|had) been|was|were) (?:timely )?filed\b"
                        r"|\b[Tt]he Court (?:(?:hereby|therefore|thus|accordingly|now) )?(?:adopts|ADOPTS|approves and adopts|"
                        r"accepts and adopts) (?:the|this|that|Magistrate|Judge)\b")
# A part of a test found met or not in the case, and a factor weighed: "The second criterion is fulfilled, as Tennessee
# is located in the United States, a signatory nation to the Convention." (Judge Morgan), "The fifth factor weighs
# against abstention because there will not be duplicative litigation if the case remains in this Court." (Judge
# Brown), "The fourth factor does not weigh in favor of dismissal." (Judge Lemelle), "The Court also possesses
# authority to grant declaratory relief, meeting the second prong of Orix.", "Second, the agreement provides for
# arbitration in a Convention signatory nation." (the court's finding on the agreement before it). A rule about the
# part is stated on a condition and stays (CONDITION_OPEN_RE): "If these four criteria are satisfied, ...", "When a
# district court dismisses with prejudice all claims against a defendant, that defendant ... meets the first
# requirement of Rule 54(b)."
_ORDINAL = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|final|last|remaining)"
_TEST_PART = r"(?:criterion|prong|factor|element|requirement|condition|consideration)"
APPLIED_RE = re.compile(
    r"\b[Tt]he " + _ORDINAL + r"(?:,? (?:and )?" + _ORDINAL + r"){0,3} (?:[A-Z][\w-]+ )?" + _TEST_PART + r"s?\b[^.;]{0,160}?\b(?:is|are|was|were) "
    r"(?:(?:thus|therefore|also|likewise|clearly|plainly|easily|not|either) )*(?:fulfilled|met|satisfied|neutral)\b"
    r"(?! (?:when|if|where|only|by|upon|once|unless)\b)"
    r"|\b[Tt]he " + _ORDINAL + r"(?:,? (?:and )?" + _ORDINAL + r"){0,3} (?:[A-Z][\w-]+ )?factors?\b[^.;]{0,160}?"
    r"\b(?:weighs?|(?:does|do|did) not weigh|weighed|(?:is|are) (?:either )?neutral)\b"
    r"|\b[Ee]ach of the [a-z]+ factors (?:is|are|was|were) (?:either )?neutral\b"
    r"|\b(?:satisf(?:ies|ied|ying)|meets|met|meeting|fulfills|fulfilled|fulfilling|fails|failed|failing) the "
    + _ORDINAL + r" (?:[A-Z][\w-]+ )?" + _TEST_PART + r"\b"
    r"|(?:^|(?<=[.;:] ))(?:(?:First|Second|Third|Fourth|Finally|Lastly|Here|Thus|Moreover|Further|Also|Likewise),? )?(?:[Tt]he|[Tt]his) "
    r"(?:[Aa]rbitration )?(?:[Aa]greement|[Cc]lause) (?:(?:also|thus|therefore|clearly|likewise) )?(?:provides for|contains|"
    r"satisf(?:y|ies)|arises out of|falls (?:within|under)|is in writing|meets|fulfills)\b"
    r"|^(?:First|Second|Third|Fourth|Finally|Lastly),? (?:the|this) (?:[Aa]rbitration )?(?:[Aa]greement|[Cc]lause)\b")
CONDITION_OPEN_RE = re.compile(r"^(?:[\w\s\u2019',-]{0,40}?, )?(?:If|When|Where|Once|Unless|Whenever|Only if|Only when)\b")


def applied(bare):
    """Whether a sentence (its words outside quotations) applies a test to the case before the court (APPLIED_RE),
    and is no rule stated on a condition."""
    return bool(APPLIED_RE.search(bare)) and not CONDITION_OPEN_RE.match(bare.lstrip())


# The tail of a citation the reader cut from its sentence ("L. Rev. 954, 955 (1933)).", Judge Vance's Rule 404(b)
# section; "552, 554 (1872)).", "July 24, 1998)."): the text closes a parenthesis it does not open, and no sentence
# stands before that parenthesis. A sentence whose own citation closes one parenthesis too many stays ("Legal
# conclusions must be supported by factual allegations. Id. (quoting Iqbal, 556 U.S. at 679))."), and so does a list
# numbered "1)", "a)".
FRAGMENT_WORD_RE = re.compile(r"(?<![\w.\u2019'-])[a-z]{3,}(?![\w.\u2019'-])")
ENUMERATOR_END_RE = re.compile(r"(?:^|(?<!\u00a7)[\s(\u201c\"])(?:[A-Za-z]|\d{1,2}|[ivxIVX]{1,4})$")


# A section heading the reader took for a sentence because it ends in a period ("B. § 1983 and the Qualified Immunity
# Claim.", Judge Vitter): an outline label, then capitalized words and small words only.
HEADING_UNIT_RE = re.compile(r"^(?:[A-Z]|[IVX]{1,4}|\d{1,2})\.\s+(?:(?:[A-Z\u00a7\d][\w.\u00a7()\u2019'/-]*|and|the|of|for|to|in|on|under|a|an|or|by|"
                             r"with|as|at|from|v\.)\s*){1,12}\.?$")


def heading_unit(u):
    t = " ".join(prop_text(u["segs"]).split())
    return u["words"] < 14 and bool(HEADING_UNIT_RE.match(t)) and len(re.findall(r"\b[A-Z][a-z]{2,}", t)) >= 2


def citation_fragment(u):
    t = u.get("text") or prop_text(u["segs"])
    depth = 0
    for i, ch in enumerate(t):
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth:
                depth -= 1
            elif not ENUMERATOR_END_RE.search(t[max(0, i - 6):i]):
                return len(FRAGMENT_WORD_RE.findall(t[:i])) < 3
    return False
# A filing of the case as the sentence's subject, with a verb of what the filing says or fails to say: "The Notice of
# Removal sets forth no facts in controversy to support a finding that the jurisdictional amount ... is satisfied."
# (Judge Zainey, Ball-Arthur). A rule about a filing has a modal or a defining verb and stays: "The complaint must
# contain ...", "The complaint need not ...", "The motion raises a factual attack if ...".
FILING_RE = re.compile(
    r"(?:^|(?<=[.;:] ))(?:(?:However|Moreover|Further|Furthermore|Additionally|Indeed|Thus|Here|But|And|Yet|Still|Instead|Rather|Notably),? "
    r"th(?:e|is|at)|The|This|That)(?: (?:instant|present|pending))? (?:Notice of Removal|[Rr]emoval [Nn]otice|(?:[A-Z][a-z]+ )?"
    r"(?:(?:[Aa]mended|[Oo]riginal|[Ss]tate[- ][Cc]ourt|[Vv]erified|[Oo]perative) )*(?:Complaint|Petition|complaint|petition)|[Mm]otion)"
    r"(?: for [A-Z][\w ]{2,40}?)? (?:(?:also|itself|further|simply|merely|only|expressly|specifically|likewise|therefore|thus) )?"
    r"(?:sets? forth\b|alleges?\b|alleged\b|asserts?\b|asserted\b|states? (?:that|no)\b|stated (?:that|no)\b|contains? no\b|contained no\b"
    r"|makes? no\b|made no\b|(?:is|was|remains) silent\b|(?:does|did) not (?:allege|assert|state|set forth|specify|identify|contain|mention"
    r"|address|plead|seek|include|indicate|show|establish|demonstrate|dispute|contest|cite|explain|provide|offer)\b"
    r"|fails? to (?:allege|assert|state|set forth|specify|identify|plead|show|establish|demonstrate|address|cite|explain|provide|offer)\b"
    r"|failed to [a-z]+\b|seeks?\b|sought\b|argues?\b|argued\b|contends?\b|contended\b|claims? that\b|names?\b|named\b"
    r"|includes? a certification\b|is (?:therefore |thus )?(?:timely|untimely|ripe|moot|properly before)\b|was (?:timely |untimely )?filed\b)")
# What the court has done in the case, or what a step would make it do: "This Court has already issued a scheduling
# order in accordance with Rule 16(b).", "a stay pursuant to § 1892.2 would force the Court to modify the scheduling
# order" (Judge Africk, Dec. 14, 2026).
COURT_ACT_RE = re.compile(r"\b[Tt]his Court has (?:already|previously|now|since) [a-z]+\b|\b[Tt]he Court has (?:already|previously) [a-z]+\b"
                          r"|\bwould (?:force|require|compel|oblige) (?:the|this) Court to\b")
# A party of the case named by a plural role after "the", capitalized ("unfavorable to the Defendants"), and a party's
# argument ("the movants\u2019 argument"). The singular ("when the Plaintiff can prove no set of facts") is how some
# judges write a general rule, so ROLE_NAME_RE leaves it.
THE_ROLES_RE = re.compile(r"\b[Tt]he (?:Plaintiffs|Defendants|Movants|Petitioners|Respondents|Claimants|Intervenors)"
                          r"(?:[\u2019']s?)?(?![\w-])")
ARGUMENT_RE = re.compile(r"\b(?:[Mm]ovants?|[Pp]laintiffs?|[Dd]efendants?|[Pp]etitioners?|[Rr]espondents?)[\u2019']s?\s+"
                         r"arguments?\b")      # not "the movant\u2019s contention that there are no disputed facts" (Celotex)
# A sentence that names a party only by its role ("Plaintiffs must \u201cnudge[] their claims across the line from
# conceivable to plausible.\u201d") in the same words in ROLE_DOCKETS of the judge's dockets or more is the judge's general
# statement (general_roles()), whatever the case: Judge Lemelle writes it in 24 rulings in 21 dockets, one-plaintiff
# cases among them.
ROLE_DOCKETS = 5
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


def _cut_text(text):
    """(text with its asides on the case before the court cut, stx.strip_asides(wide=True); the number cut)."""
    new = stx.strip_asides(text, wide=True)
    return new, (len(stx.case_asides(text)) - len(stx.case_asides(new))) if new != text else 0


def cut_asides(per, by_rid):
    """The draft's fourth exception to its extractive rule: an aside that speaks of the judge's own case alone ("When,
    as here, the plaintiff has alleged an indeterminate amount of damages", "the nonmovant\u201d\u2014here, Pittman\u2014\u201cand
    draw[s]", "(here, Bufkin)") is cut from a sentence the judge otherwise states in general terms, where the sentence
    left reads as a sentence (stx.strip_asides(wide=True)). The unit is the sentence without the aside, marked "cut",
    and is read again for the words of its case (stx.is_specific() with the ruling's case terms), so a sentence that
    still names the case stays out. The aside must lie in the unit's own words, not in a citation."""
    terms = {}
    for blocks in per.values():
        for b in blocks:
            for u in b["units"]:
                if u.get("cut") or not stx.case_asides(u["text"]):
                    continue
                text, n = _cut_text(u["text"])
                if not n:
                    continue
                segs, m = [], 0
                for s in u["segs"]:
                    if isinstance(s, str):
                        s, k = _cut_text(s)
                        m += k
                    segs.append(s)
                if m != n:
                    continue
                rid = b["rid"]
                if rid not in terms:
                    row = by_rid.get(rid) or {}
                    try:
                        doc = stx.read_doc(text_path(row).read_text(encoding="utf-8", errors="replace"))
                        terms[rid] = stx.case_terms(doc, row.get("title") or "")
                    except (OSError, KeyError):
                        terms[rid] = None
                if terms[rid] is None:
                    continue
                own = prop_text(segs)
                u.update({"uncut": u["text"], "text": text, "segs": segs, "cut": True, "sh": shingles(own),
                          "words": len(WORD_RE.findall(own.lower())), "specific": stx.is_specific(text, terms[rid])})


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


DOUBLE_SPAN_RE = re.compile(r"\u201c([^\u201c\u201d]*)\u201d")
# a single mark that can close: not between two letters ("party\u2019s" is an apostrophe)
SINGLE_MARK_RE = re.compile(r"\u2018|(?<=(.))\u2019(?![A-Za-z])")


def single_slip(t):
    """Whether a double quotation in t holds a single quotation that it does not close ("\u2018any order or other
    decision . . . [that] does not end the action.\u201d") or a single closing mark that closes nothing ("... for
    reconsideration\u2019 governing final orders.\u2019\u201d"). A single closing mark is also an apostrophe ("the parties\u2019
    rights"), so a quotation is read as a slip only where it opens more single quotations than any reading of its
    marks closes, or where a mark right before the closing double mark, after a letter other than s or after
    punctuation, follows no open single quotation (marks after an s count as apostrophes there)."""
    for m in DOUBLE_SPAN_RE.finditer(t):
        inner = m.group(1)
        marks = list(SINGLE_MARK_RE.finditer(inner))
        opens = sum(1 for x in marks if x.group(0) == "\u2018")
        if opens > len(marks) - opens:
            return True
        depth = 0
        for x in marks:
            if x.group(0) == "\u2018":
                depth += 1
            elif x.group(1) in ("s", "S"):
                continue
            elif depth:
                depth -= 1
            elif x.end() == len(inner):
                return True
    return False


SPLIT_RULE_RE = re.compile(r"(?:\bR\. (?:Civ|Evid|App|Crim)\. P\.|\bRules?|§) \d \d")
# A hyphen the PDF set apart from the word before it ("a Rule 12(b)(6) -type analysis").
SPACED_HYPHEN_RE = re.compile(r"(?<=[\w)]) -(?=[a-z]{2,}\b)")


def flawed(u):
    """A unit whose text carries a slip: curly quotation marks that do not pair (single_slip for single marks), a
    word split in two, a rule's number split in two ("Fed. R. Civ. P. 5 4(b)", which is then not read as a citation),
    a hyphen set apart from its word ("Rule 12(b)(6) -type"), or a citation's case name run into the next sentence."""
    t = prop_text(u["segs"])
    # (a rule citation cut at the split: {"lit": "Fed. R. Civ. P. 5"} before " 4(b).")
    cut = any(isinstance(a, dict) and (a.get("lit") or "")[-1:].isdigit() and isinstance(b, str) and re.match(r" \d", b)
              for a, b in zip(u["segs"], u["segs"][1:]))
    return (t.count("\u201c") != t.count("\u201d") or single_slip(t) or bool(split_words(t)) or bool(SPLIT_RULE_RE.search(t)) or cut
            or bool(SPACED_HYPHEN_RE.search(t))
            or bool(u["segs"] and isinstance(u["segs"][0], str) and CAPTION_RUN_RE.match(u["segs"][0])))


def usable(u):
    """A unit the draft can carry: a general statement of law whose citations all resolved, citing no record, that
    does not refer to the opinion it came from or to the case before the court, name a party of that case, or speak
    in the first person outside a quotation."""
    if u["specific"] or u["rec"] or u["amb"] or u["words"] < 4 or u.get("party") or u.get("superseded"):
        return False
    bare = outside_quotes(prop_text(u["segs"]))
    return not (BACKREF_RE.search(bare) or (not u.get("block") and FIRST_PERSON_RE.search(bare)) or HERE_RE.search(bare)
                or ((ROLE_NAME_RE.search(bare) or THE_ROLES_RE.search(bare)) and not u.get("general"))
                or FINDING_RE.search(bare) or ARGUMENT_RE.search(bare) or FILING_RE.search(bare) or COURT_ACT_RE.search(bare)
                or DECREE_RE.search(bare) or applied(bare) or citation_fragment(u) or heading_unit(u))


def general_roles(per):
    """Mark ("general") each unit that names a party only by its role and that its judge writes in the same words in
    ROLE_DOCKETS dockets or more, across the judge's standards: usable() lets the role name stand there."""
    for judge in sorted({c for c, _t in per}):
        dockets, units = collections.defaultdict(set), []
        for (c, _t), blocks in sorted(per.items()):
            if c != judge:
                continue
            for b in blocks:
                for u in b["units"]:
                    if u["specific"] or u["rec"] or u["amb"] or u["words"] < 4:
                        continue
                    bare = outside_quotes(prop_text(u["segs"]))
                    if ROLE_NAME_RE.search(bare) or THE_ROLES_RE.search(bare):
                        w = wording(u)
                        dockets[w].add(b["rid"].split("|")[0])
                        units.append((u, w))
        for u, w in units:
            if len(dockets[w]) >= ROLE_DOCKETS:
                u["general"] = True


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


def lit_only(u):
    """A unit whose one citation is a rule or statute with no signal: the copy rule_cite() takes the citation from."""
    cites = [x for x in u["segs"] if isinstance(x, dict)]
    return len(cites) == 1 and "lit" in cites[0] and not cites[0].get("sig") and not cites[0].get("in")


def uncited_quotation(u):
    """A unit without a citation that ends in a quotation: the wording rule_cite() can give a rule's citation."""
    segs = u["segs"]
    if not segs or any(isinstance(x, dict) for x in segs) or not isinstance(segs[-1], str):
        return False
    return bool(CLOSE_QUOTE_RE.search(segs[-1])) and segs[-1].rstrip().endswith(("\u201d", "\u2019", '"'))


def wording(u):
    """A unit's wording, for counting which wording the judge uses: its own words with spacing and quotation marks
    evened out, and the authorities it cites."""
    t = prop_text(u["segs"]).replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([,.;:)])", r"\1", t)
    return (t, tuple(u["keys"]))


PRONOUN_WORD_RE = re.compile(r"\b(?:he or she|his or her|him or her|her or his|he|she|him|her|his|hers|himself|herself"
                             r"|they|them|their|theirs|themselves|it|its|itself)\b")
BRACKETED_PRONOUN_RE = re.compile(r"\[(?:he or she|his or her|him or her|he|she|him|her|his|hers|himself|herself|they"
                                  r"|them|their|theirs|themselves|it|its|itself)\]", re.I)


def letters_of(u):
    """A unit's words alone, letters and digits in lower case: two wordings that differ only in punctuation
    ("Section 1442(a)(1), “is" and "Section 1442(a)(1) “is") read the same."""
    t = re.sub(r"[\[\]'’‘]", "", wording(u)[0].lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def wording_class(u):
    """The wordings counted as one in the vote: the same words but for punctuation or a pronoun ("in support of his
    claim that would entitle him to relief" and "... her claim that would entitle her to relief") or the spacing and
    hyphens inside words, with the same authorities."""
    # the letters and digits run together: a hyphen, a closed compound ("fact-finder", "factfinder"), or a word the
    # PDF broke ("ju dg me nt") is not another wording
    return (PRONOUN_WORD_RE.sub("P", letters_of(u)).replace(" ", ""), tuple(u["keys"]))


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


def fresh_copies(dates, newest=None):
    """The copies of a sentence that vote on its wording, from {copy: date}: those no more than VOTE_YEARS older than
    the sentence's newest copy (`newest`, a date; by default the newest of `dates`). When no copy is that new (the
    newest copy is one the draft cannot print), every copy votes."""
    if not dates or VOTE_YEARS is None:
        return set(dates)
    top = dt.date.fromisoformat(max([newest] + list(dates.values())) if newest else max(dates.values()))
    keep = {k for k, d in dates.items() if (top - dt.date.fromisoformat(d)).days <= 366 * VOTE_YEARS}
    return keep or set(dates)


def fresh_reps(st, cls):
    """{group: its rulings (one for each set of copies) that vote} for the wordings cls of one sentence: a ruling
    more than VOTE_YEARS older than the newest ruling that states any of the wordings does not vote (fresh_copies()),
    unless it states the wording of that newest ruling: the bound keeps old copies from outvoting the judge's newest
    statement and takes nothing from it."""
    dates = {}
    for g in cls:
        for rid in st.groups[g].get("rids") or ():
            k = (g, st.copy[rid])
            dates[k] = max(dates.get(k, ""), st.date[rid])
    if not dates:
        return {g: set(st.groups[g]["reps"]) for g in cls}
    keep = fresh_copies(dates)
    top = max(dates.values())
    lead = {g for (g, _r), d in dates.items() if d == top}
    return {g: {r for h, r in (dates if g in lead else keep) if h == g} for g in cls}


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
        self.stale = None       # _current_template(): the rulings of a version the judge no longer uses
        self.template = self._current_template()
        self.cur_rids = self._current_pool()
        self.M = len(self.cur_rids)
        self.current = set(self.cur_rids)
        self.csup = [len(g["reps"] & self.current) for g in self.groups]
        self.rsup = [len(g["reps"] & self.recent) for g in self.groups]
        self.version = [self._version(gi) for gi in range(len(self.groups))]
        self.props = [set(ck.match(topic, prop_text(self.unit(v)["segs"]))) if v else set() for v in self.version]
        self.words = [content_words(prop_text(self.unit(v)["segs"])) if v else frozenset() for v in self.version]
        self.joined = {}        # assemble(): a draft group -> the wordings of its sentence counted with it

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
        usable sentences or more in half of its newest rulings (its core): of those, the version with the most weight
        among the CURRENT_POOL newest dockets (VERSION_DECAY), then the newest; else the version with the largest core
        of two or more; else None (the newest rulings, whatever their version). Each docket's newest ruling votes once.
        A version for a special ground (SPECIAL_SUBJECTS), then a version none of whose shared sentences states a core
        rule of the standard, comes after the others. Sets alt_template: the rulings of the judge's other current
        version (the next version that holds two of the newest dockets or one of the NEWEST_HOLD newest), else None."""
        of = {}
        for ti, t in enumerate(self.templates):
            for r in t["rids"]:
                of[r] = ti
        votes, first, weight, at = collections.Counter(), {}, collections.Counter(), collections.defaultdict(list)
        for i, r in enumerate(self._newest_by_case(self.reps, CURRENT_POOL)):
            ti = of.get(r)
            if ti is None:
                continue
            votes[ti] += 1
            weight[ti] += VERSION_DECAY ** i
            at[ti].append(i)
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
        self.alt_template = None
        if strong:
            # the most weight (VERSION_DECAY), then the newest; a version for a special ground, then a version that
            # states no core rule of the standard, after the others
            rank = sorted(strong, key=lambda ti: (self._special(ti), not self._states_core(ti), -round(weight[ti], 9), first[ti]))
            best = rank[0]
            alt = next((ti for ti in rank[1:] if len(at[ti]) >= 2 or at[ti][0] < NEWEST_HOLD), None)
            if alt is not None:
                self.alt_template = self.templates[alt]["rids"]
        else:
            good = [ti for ti in cands if cores[ti] >= 2]
            if not good:
                return None
            best = max(good, key=lambda ti: (cores[ti], votes[ti], -first[ti]))
        rids = self.templates[best]["rids"]
        # a version the judge no longer uses: each of the judge's STALE_AFTER newest rulings on the standard is newer
        # than its newest ruling, by more than CURRENT_YEARS for the newest. The draft is then one ruling's section
        # (assemble(): fallback()).
        if len(self.reps) > STALE_AFTER and not set(rids) & set(self.reps[:STALE_AFTER]):
            gap = dt.date.fromisoformat(self.date[self.reps[0]]) - dt.date.fromisoformat(max(self.date[r] for r in rids))
            if gap.days > 366 * CURRENT_YEARS:
                self.stale = rids
                self.alt_template = None
                return None
        return rids

    def _shared(self, ti):
        """Version ti's shared sentences: the groups with a usable member that stand in half of its newest rulings."""
        pool = set(self._pool_of(self.templates[ti]["rids"], version=True))
        need = max(2, math.ceil(TEMPLATE_SHARE * len(pool)))
        return [gi for gi, g in enumerate(self.groups) if len(g["reps"] & pool) >= need
                and any(usable(self.unit(m)) for m in g["members"])]

    def _special(self, ti):
        """Whether most of version ti's shared sentences speak to one of SPECIAL_SUBJECTS."""
        rx = [r for k, _l, r in subjects_for(self.topic) if k in SPECIAL_SUBJECTS]
        if not rx:
            return False
        core = self._shared(ti)
        hits = sum(1 for gi in core if any(r.search(subject_text(self.unit(self.groups[gi]["members"][0])["segs"])) for r in rx))
        return bool(core) and 2 * hits > len(core)

    def _states_core(self, ti):
        """Whether one of version ti's shared sentences states a core rule of the standard (the checklist's core
        propositions); True when the checklist names none."""
        want = {p.key for p in ck.CHECKLIST.get(self.topic, ()) if p.core}
        if not want:
            return True
        for gi in self._shared(ti):
            u = next(self.unit(m) for m in self.groups[gi]["members"] if usable(self.unit(m)))
            if want & set(ck.match(self.topic, prop_text(u["segs"]))):
                return True
        return False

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

    def as_version(self, rids):
        """This standard seen from another version of the section (the rulings rids): the same rulings and groups,
        with that version's current rulings and the wordings they use."""
        o = copy.copy(self)
        o.template, o.alt_template = rids, None
        o.cur_rids = o._current_pool()
        o.M = len(o.cur_rids)
        o.current = set(o.cur_rids)
        o.csup = [len(g["reps"] & o.current) for g in o.groups]
        o.version = [o._version(gi) for gi in range(len(o.groups))]
        o.props = [set(ck.match(o.topic, prop_text(o.unit(v)["segs"]))) if v else set() for v in o.version]
        o.words = [content_words(prop_text(o.unit(v)["segs"])) if v else frozenset() for v in o.version]
        o.fb_rank = None
        return o

    # ---- wordings

    def _vote(self, members, key, newest=None):
        """{wording: vote} over members (newest first): each ruling (each set of copies) votes once, for the wording
        key(member) of its newest member, its vote weighing WORDING_DECAY times the vote of the ruling just newer;
        the current version's rulings decide when WORDING_VOTERS of them or more vote, then the recent rulings, then
        all. A member more than VOTE_YEARS older than the sentence's newest copy (`newest`, a date; by default the
        newest member) does not vote (fresh_copies()), unless its wording is that of the newest member that votes."""
        votes = collections.Counter()
        fresh = fresh_copies({m: self.date[self.blocks[m[0]]["rid"]] for m in members}, newest)
        # (an older copy of the wording of the newest copy that votes still counts: the bound keeps old copies from
        # outvoting the judge's newest statement and takes nothing from it)
        lead = next((key(m) for m in members if m in fresh), None) if len(fresh) < len(members) else None
        for pool in (self.current, self.recent, None):
            votes, seen = collections.Counter(), set()
            for m in members:
                rep = self.copy[self.blocks[m[0]]["rid"]]
                if (pool is not None and rep not in pool) or rep in seen or not (m in fresh or key(m) == lead):
                    continue
                votes[key(m)] += WORDING_DECAY ** len(seen)
                seen.add(rep)
            if len(seen) >= WORDING_VOTERS or (pool is None and votes):
                break
        return votes

    def _version(self, gi):
        """The wording the draft uses for a group: of its usable members (those with a citation when any has one),
        the wording most of the current version's rulings use (each ruling votes once), then of the recent rulings,
        then of all, each ruling's vote weighing WORDING_DECAY times the vote of the ruling just newer; a pool decides
        when WORDING_VOTERS of its rulings or more vote (_vote). Wordings that differ only in punctuation or in a
        pronoun count as one (wording_class). On a tie (within WORDING_TIE), a neutral wording over one that names a
        party's sex, then the newest. Of the wording chosen: the pronouns of the quoted source where a bracket shows
        that a ruling altered them, else those most of the judge's rulings use (pronoun_form); then the punctuation
        the vote favors."""
        members = [(bi, ui) for bi, ui in self.groups[gi]["members"] if usable(self.blocks[bi]["units"][ui])]
        if not members:
            return None
        cited = [m for m in members if cites_any(self.unit(m))]
        if cited:
            # a quotation of a rule or statute left uncited votes too: rule_cite() gives it the citation the judge's
            # other copies carry (Judge Africk's "Federal Rule of Civil Procedure 12(b)(6) allows for dismissal of a
            # complaint for ...", uncited in 14 of his 25 newest rulings; the copies of 2023 cite the rule)
            lit = any(lit_only(self.unit(m)) for m in cited)
            members = [m for m in members if cites_any(self.unit(m)) or (lit and uncited_quotation(self.unit(m)))]
        cls = {m: wording_class(self.unit(m)) for m in members}
        # the sentence's newest copy, whether or not the draft can print it: copies more than VOTE_YEARS older do not vote
        newest = max(self.date[self.blocks[bi]["rid"]] for bi, _ui in self.groups[gi]["members"])
        votes = self._vote(members, cls.get, newest)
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
            voted = bool(votes)
            votes = collections.Counter({w: c for w, c in votes.items() if any(cls[m] == w for m in clean)})
            if not votes and voted and VOTE_YEARS is not None:
                # the copies new enough to vote all carry a slip (Judge Vance's "Fed. R. Civ. P. 5 4(b)" of Aug. 6,
                # 2026): the clean copies vote, all of them when none is within VOTE_YEARS of the newest copy
                votes = self._vote(clean, cls.get, newest)
            if not votes:
                return clean[0]

        def top(ms, votes, key):
            # wordings within WORDING_TIE of the most votes tie: a neutral one, then the newest
            best = max(votes.values())
            tops = [m for m in ms if votes.get(key(m), 0) >= best * (1 - WORDING_TIE)]
            return next((m for m in tops if neutral(m)), tops[0])
        pick = top(members, votes, cls.get)
        same = self.pronoun_form([m for m in members if cls[m] == cls[pick]], neutral)
        if len(same) == 1:
            return same[0]
        exact = {m: wording(self.unit(m)) for m in same}
        return top(same, self._vote(same, exact.get, newest), exact.get)

    def pronoun_form(self, members, neutral):
        """Of members that state one wording (wording_class, newest first), those of the form whose pronouns the
        draft prints: the quoted source's ("his claim" over the "[her] claim" a ruling altered it to), then the form
        most of the judge's rulings use (each set of copies once), then a neutral one, then the newest."""
        forms, order = collections.defaultdict(set), {}
        for k, m in enumerate(members):
            f = letters_of(self.unit(m))
            forms[f].add(self.copy[self.blocks[m[0]]["rid"]])
            order.setdefault(f, k)
        if len(forms) == 1:
            return members
        first = {f: members[order[f]] for f in forms}
        altered = {f: bool(BRACKETED_PRONOUN_RE.search(prop_text(self.unit(first[f])["segs"]))) for f in forms}
        f = min(forms, key=lambda f: (altered[f], -len(forms[f]), not neutral(first[f]), order[f]))
        return [m for m in members if letters_of(self.unit(m)) == f]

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
        cut = self.__dict__.setdefault("cut_src", {}).setdefault(g, set())   # rulings that hold it less an aside (cut_asides)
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
                    if u.get("cut"):
                        cut.add(b["rid"])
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
        judge's rulings that hold both (a current ruling counts CURRENT_WEIGHT times); on a tie, where it agrees with
        the most pair orders of the rulings that state a draft sentence in another wording counted with it
        (self.joined: Judge Lemelle's Rule 15(a)(2) sentence comes before the Foman factors in the rulings that word
        it otherwise)."""
        gs = list(dict.fromkeys(gs))
        if len(gs) < 2:
            return gs
        pos = collections.defaultdict(dict)
        for g in gs:
            for rid, w in self.where[g].items():
                if self.copy[rid] == rid:
                    pos[rid][g] = w
        # where a ruling states a draft sentence only in another wording counted with it (assemble(), slot_joins())
        alias = collections.defaultdict(dict)
        for g in gs:
            for h in self.joined.get(g, ()):
                if h in gs:
                    continue
                for rid, w in self.where[h].items():
                    if self.copy[rid] == rid and g not in pos[rid]:
                        alias[rid].setdefault(g, w)
        pair, jpair = collections.Counter(), collections.Counter()
        for rid in set(pos) | set(alias):
            d = dict(pos.get(rid, {}))
            d.update(alias.get(rid, {}))
            if len(d) < 2:
                continue
            w = CURRENT_WEIGHT if rid in self.current else 1
            items = sorted(d.items(), key=lambda kv: kv[1])
            mine = pos.get(rid, {})
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    a, b = items[i][0], items[j][0]
                    if a in mine and b in mine:
                        pair[(a, b)] += w
                    else:
                        jpair[(a, b)] += w
        pool = [r for r in (self.cur_rids or []) if len(pos.get(r, {})) >= 2] or \
               [r for r in self.reps if len(pos.get(r, {})) >= 2]
        if pool:
            spine = max(pool, key=lambda r: (len(pos[r]), -self.place[r]))
            seq = [g for g, _w in sorted(pos[spine].items(), key=lambda kv: kv[1])]
        else:
            seq = [gs[0]]
        rest = sorted((g for g in gs if g not in seq), key=lambda g: (-self.csup[g], -self.sup[g], g))
        for g in rest:
            if not any(pair[(x, g)] or pair[(g, x)] or jpair[(x, g)] or jpair[(g, x)] for x in seq):
                # never beside the others: by its place in its own section
                bi, ui = self.version[g]
                share = ui / max(1, len(self.blocks[bi]["units"]) - 1)
                seq.insert(round(share * len(seq)), g)
                continue
            best_i, best_v = 0, None
            for i in range(len(seq) + 1):
                v = (sum(pair[(x, g)] for x in seq[:i]) + sum(pair[(g, y)] for y in seq[i:]),
                     sum(jpair[(x, g)] for x in seq[:i]) + sum(jpair[(g, y)] for y in seq[i:]))
                if best_v is None or v > best_v:
                    best_i, best_v = i, v
            seq.insert(best_i, g)
        return seq

    def breaks(self, order):
        """Paragraph breaks between consecutive groups of the draft: a break where most of the judge's rulings that
        hold both, one right after the other, start a new paragraph between them (the current version's first), and
        on a tie where the newest of them does; the NEWEST_BREAKS newest current rulings that hold them so decide when
        they agree."""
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
            if votes[0] == votes[1] and votes[0]:
                # a tie goes to the newest ruling that holds them so (Judge Barbier's newest Daubert ruling breaks
                # before the reliability paragraph; one older ruling does not)
                rids = self.cur_rids if pool is not None else self.rids
                out.append(next((v for v in (self._break_at(a, b, r, order) for r in rids) if v is not None), False))
            elif votes[0] or votes[1]:
                out.append(votes[1] > votes[0])
            else:
                # No ruling holds the two one after the other in one section. A ruling that holds them in two of its
                # sections votes: b starts a paragraph there when no sentence of the draft stands before it in its own
                # paragraph (the sentences left out do not count: "The Court also possesses authority to grant
                # declaratory relief, meeting the second prong of Orix.", a finding, opened the paragraph of Judge
                # Lemelle's "Federal district courts have original jurisdiction ...", which had then run on from the
                # section before it). Without such a ruling, b's place in the paragraph of its own section decides.
                votes = [0, 0]
                for rid, (bb, ub) in self.where[b].items():
                    wa = self.where[a].get(rid)
                    if not wa or wa[0] == bb:
                        continue
                    u = self.blocks[bb]["units"]
                    k = ub - 1
                    while k >= 0 and u[k]["para"] == u[ub]["para"] and u[k]["g"] not in order:
                        k -= 1
                    votes[k < 0 or u[k]["para"] != u[ub]["para"]] += 1
                if votes[0] or votes[1]:
                    out.append(votes[1] >= votes[0])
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


def dropped_connective(segs):
    """The leading connective strip_connective() leaves out of the unit's segments, as the judge wrote it without the
    comma ("However", "In addition", "First"); "" when it leaves none out. unit_json() carries it as the unit's "lc"."""
    if not segs or not isinstance(segs[0], str):
        return ""
    m = CONNECTIVE_RE.match(segs[0])
    if not m or not segs[0][m.end():]:
        return ""
    return m.group(0).strip().rstrip(",").strip()


# Two wordings that seldom stand in one ruling together (ALT_TOGETHER) and state a proposition of the checklist in
# common are one sentence, too, when the shorter one's content words (ALT_CONTAIN_MIN at least, a leading connective
# aside, plural and singular as one) stand in the longer one (ALT_CONTAIN): "However, leave to amend is not automatic."
# beside "Leave to amend 'is in no way automatic, but the district court must possess a substantial reason to deny
# a party's request for leave to amend.'"
ALT_CONTAIN = 0.75
ALT_CONTAIN_MIN = 3
CONNECTIVE_WORDS = frozenset("""however moreover further furthermore additionally also thus therefore accordingly indeed
nonetheless nevertheless still similarly likewise instead rather notably importantly consequently hence""".split())


def contained(st, g, h, share, least):
    """The shorter of groups g's and h's wordings holds `least` content words at least, and `share` of them stand in the
    longer (a leading connective aside, plural and singular as one): (bool, words in common)."""
    a, b = (_stems(st.words[x] - CONNECTIVE_WORDS) for x in (g, h))
    if not a or not b:
        return False, 0
    lo = min(len(a), len(b))
    shared = len(a & b)
    return lo >= least and shared >= share * lo, shared


def alt_classes(st, gs, contain=False):
    """The groups gs joined into classes of alternative wordings of one sentence: union of st.alternative pairs, and,
    with `contain` (the draft and "Other rules the judge states"), of pairs that seldom stand in one ruling together,
    share a proposition of the checklist, and whose shorter wording stands in the longer (contained(), ALT_CONTAIN)."""
    parent = {g: g for g in gs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    gs = list(gs)
    for i in range(len(gs)):
        for j in range(i):
            g, h = gs[i], gs[j]
            if st.alternative(g, h) or (contain and st.props[g] & st.props[h] and st.together(g, h) < ALT_TOGETHER
                                        and contained(st, g, h, ALT_CONTAIN, ALT_CONTAIN_MIN)[0]):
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
    stand in one place of the judge's sections (SLOT_BOTH, SLOT_ONE, SLOT_CONTAIN) and never in one ruling together; the checklist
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
                    held = bool(st.props[g]) == bool(st.props[h]) and contained(st, g, h, SLOT_CONTAIN, SLOT_CONTAIN_MIN)[0]
                    for pa, na in nb[g]:
                        for pb, nb_ in nb[h]:
                            sp, sn = same(pa, pb), same(na, nb_)
                            if (sp and sn and shared >= SLOT_SHARED and wj >= SLOT_BOTH) or ((sp or sn) and (wj >= SLOT_ONE or held)):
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


# Two draft sentences quote one passage of one authority when the shorter quotation (QUOTE_SAME_MIN words at least)
# has QUOTE_SAME of its words in the longer: Judge Fallon's Kumho Tire quotation ("employs in the courtroom the same
# level of intellectual rigor ...", at 152) in the Daubert paragraph and again after "In sum,".
QUOTE_SAME = 0.85
QUOTE_SAME_MIN = 12


def quote_words(st, g):
    """The words of group g's wording inside quotation marks, in lower case: [set of words of each quotation]."""
    text = prop_text(st.unit(st.version[g])["segs"])
    return [set(re.findall(r"[a-z]+", q.lower())) for q in QUOTED_RE.findall(text)]


def same_quote(st, a, b):
    """Draft groups a and b quote one passage (QUOTE_SAME) of an authority both cite."""
    if not (authorities(st, a) & authorities(st, b)):
        return False
    for qa in quote_words(st, a):
        for qb in quote_words(st, b):
            lo = min(len(qa), len(qb))
            if lo >= QUOTE_SAME_MIN and len(qa & qb) >= QUOTE_SAME * lo:
                return True
    return False


# Optional subjects that turn on the party or the motion before the court, not on the law: a draft sentence on one
# of them goes to its optional paragraph when a current ruling of the version has no sentence on the subject
# (party_subject_sentences()).
PARTY_SUBJECTS = ("prose", "unopposed")


def party_subject_sentences(st, chosen):
    """The draft sentences (chosen) on a subject of PARTY_SUBJECTS that some current ruling states nothing on: the
    sentence belongs in the subject's optional paragraph. Judge Morgan's "However, a document filed pro se, including
    an objection to a magistrate judge's report and recommendation, is to be liberally construed" stands in two of
    her five current rulings on reports and recommendations; the other three, for parties with counsel, say nothing
    of pro se filings."""
    subjects = {k: rx for k, _l, rx in subjects_for(st.topic) if k in PARTY_SUBJECTS}
    if not subjects or not st.cur_rids:
        return set()
    said = collections.defaultdict(set)       # subject -> current rulings with a sentence on it
    for b in st.blocks:
        if b["rid"] not in st.current:
            continue
        for u in b["units"]:
            text = subject_text(u["segs"])
            for k, rx in subjects.items():
                if rx.search(text):
                    said[k].add(b["rid"])
    cur = set(st.current)
    out = set()
    for g in chosen:
        text = subject_text(st.unit(st.version[g])["segs"])
        for k, rx in subjects.items():
            if rx.search(text) and not cur <= said[k]:
                out.add(g)
                break
    return out


# A sentence that only answers the one before it: a condition whose clause is a pronoun and a helping verb, "so", or
# "not" ("If they are, the Court can “disregard” their Louisiana citizenship"; "If so, then the second inquiry is";
# "When filed after, the motion falls under Rule 60(b)").
ANSWER_OPEN_RE = re.compile(
    r"[“\"‘]?(?:If|When|Where|Once)\s+(?:(?:they|he|she|it)\s+(?:are|is|do|does|did|can|cannot|have|has|was|were|will|"
    r"would|may|must)(?:\s+not)?|so|not|(?:filed|made|served|brought|raised|done|decided)\s+(?:after|before|later|"
    r"earlier|thereafter|so))\s*,")


def answered(st, chosen):
    """chosen without each sentence that only answers the sentence before it (ANSWER_OPEN_RE) where the draft, in its
    order, does not hold that sentence right before it: Judge Long's improper-joinder draft had opened "If they are, the
    Court can “disregard” their Louisiana citizenship", the answer to a sentence about the defendants of two cases."""
    while True:
        order = st.order(chosen)
        gone = {g for i, g in enumerate(order)
                if ANSWER_OPEN_RE.match(prop_text(st.unit(st.version[g])["segs"]))
                and st.before_in_source(g) != (order[i - 1] if i else None)}
        if not gone:
            return chosen
        chosen = [g for g in chosen if g not in gone]


def lean_close(st, order):
    """order with each sentence that leans on the one before it (dangles(), its connective stripped: "This authority
    is based on the power of district courts") set right after the sentence it follows in its ruling, when the draft
    holds that sentence earlier, the two stand in one paragraph (breaks()), and none of the judge's rulings states the
    leaning sentence after the one the order puts before it (Judge Fallon's Rule 41(b) draft had "A dismissal is with
    prejudice if ..." between Rule 41(b)'s words and "This authority")."""
    out = list(order)
    for g in order:
        i = out.index(g)
        p = st.before_in_source(g)
        if not i or p is None or p not in out:
            continue
        k = out.index(p)
        if k >= i - 1 or not dangles(opening(st, g, strip=True)):
            continue
        prev = out[i - 1]
        if any(ui and st.blocks[bi]["units"][ui - 1]["g"] == prev for bi, ui in st.groups[g]["members"]):
            continue
        if st.breaks([p, g])[1]:
            continue
        out.pop(i)
        k += 1
        while k < len(out) and st.before_in_source(out[k]) == p and dangles(opening(st, out[k], strip=True)):
            k += 1
        out.insert(k, g)
    return out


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


def section_groups(st, rid):
    """The usable sentences of ruling rid's sections on the standard, in its order (each group once); a sentence that
    leans on the one before it ("The rule allows a defendant to seek dismissal") stays out with it."""
    out, prev = [], False
    for b in st.blocks:
        if b["rid"] != rid:
            continue
        for k, u in enumerate(b["units"]):
            ok = usable(u) and bool(st.version[u["g"]])
            if (ok and k and not prev and b["units"][k - 1]["para"] == u["para"]
                    and dangles(prop_text(strip_connective(u["segs"])))):
                ok = False
            if ok:
                out.append(u["g"])
            prev = ok
    return list(dict.fromkeys(out))


def fallback_rank(st):
    """The judge's FALLBACK_POOL newest sections with two usable sentences or more, best first: a section that names
    no rule of another procedure (other_procedure()), then the one whose usable sentences the judge states most
    elsewhere (the sum of their support), then the one with more of them, then the newest. [(ruling, groups)]."""
    out = []
    for rid in st.reps[:FALLBACK_POOL]:
        gs = section_groups(st, rid)
        if len(gs) >= 2:
            out.append(((not other_procedure(st, gs), sum(st.sup[g] for g in gs), len(gs), -st.place[rid]), rid, gs))
    out.sort(key=lambda x: x[0], reverse=True)
    return [(rid, gs) for _k, rid, gs in out]


def other_procedure(st, gs):
    """Whether one of the sentences gs names a rule or statute of another procedure than the standard's
    (OTHER_PROCEDURE_RE): a section written for a limitation action or a bankruptcy appeal. Such a section comes after
    the judge's general sections in fallback_rank() (Judge Morgan's new-trial section of In re Coupel, "made applicable
    to bankruptcies via Federal Rule of Bankruptcy Procedure 9023", after the section of Rayne Memorial; the antisuit
    injunction section of Ganpat, a limitation action, after the preliminary-injunction section of Oct. 15, 2025)."""
    return any(OTHER_PROCEDURE_RE.search(prop_text(st.unit(st.version[g])["segs"])) for g in gs)


def fallback(st):
    """With no version the judge repeats: the usable sentences of the section fallback_rank() ranks first (the newest
    section's when none of the FALLBACK_POOL newest has two)."""
    rank = fallback_rank(st)
    st.fb_rank = rank
    return rank[0][1] if rank else section_groups(st, st.reps[0])


def alt_current(st, rids):
    """Whether a second version of the section (the rulings rids) is current: its newest ruling is no more than
    CURRENT_YEARS older than the judge's newest ruling on the standard (Judge Vitter's three Daubert rulings of Feb.
    and July 2022, a version none of the judge's rulings since states, are not offered beside the draft)."""
    gap = dt.date.fromisoformat(st.date[st.reps[0]]) - dt.date.fromisoformat(max(st.date[r] for r in rids))
    return gap.days <= 366 * CURRENT_YEARS


def unit_authorities(u):
    """The authorities a unit cites: case keys, and the sections of the statutes and rules it cites (as authorities())."""
    out = set(u.get("keys") or ())
    for s in _walk(u["segs"]):
        if "lit" in s:
            out.add(re.sub(r"\(.*$", "", s["lit"]).strip(" .,;"))
    return out


def court_citers(topic):
    """{case authority: the rulings (any judge of the court) whose sections on the standard cite it}; {} before build()
    has read the court's sections."""
    memo = COURT.setdefault("_citers", {})
    if topic not in memo and "_per" in COURT:
        out = collections.defaultdict(set)
        for (_code, t), blocks in COURT["_per"].items():
            if t == topic:
                for b in blocks:
                    for u in b["units"]:
                        for k in u.get("keys") or ():
                            out[k].add(b["rid"])
        memo[topic] = out
    return memo.get(topic, {})


def states_standard(st, rid):
    """Whether ruling rid's section states the standard: one of its usable sentences states a proposition of the
    standard's checklist, or cites an authority that another of the judge's rulings on the standard cites (copies of
    the ruling aside), or a case that another judge's ruling on the standard cites (court_citers(): the declaratory
    judgment inquiry of Orix and Trejo, which the abstention checklist does not list). A section typed under the
    standard by its heading alone does not (the Rule 4(m) analysis under "Request to Reconsider Dismissed Claims
    Against ...", which states no rule of reconsideration). A standard without a checklist cannot be judged this way:
    its sections pass."""
    if not ck.CHECKLIST.get(st.topic):
        return True
    gs = set(section_groups(st, rid))
    if any(st.props[g] for g in gs):
        return True
    own = {r for r in st.rids if st.copy[r] == st.copy[rid]}
    mine, others, cases = set(), set(), set()
    for b in st.blocks:
        for u in b["units"]:
            if b["rid"] not in own:
                others |= unit_authorities(u)
            elif b["rid"] == rid and u["g"] in gs:
                mine |= unit_authorities(u)
                cases |= set(u.get("keys") or ())
    if mine & others:
        return True
    citers = court_citers(st.topic)
    return any(citers.get(k, set()) - own for k in cases)


def special_section(st, rid):
    """Whether most of the usable sentences of ruling rid's section speak to one of SPECIAL_SUBJECTS: a section for a
    special ground (federal officer removal), which is no alternative to the general section."""
    rx = [r for k, _l, r in subjects_for(st.topic) if k in SPECIAL_SUBJECTS]
    if not rx:
        return False
    us = [u for b in st.blocks if b["rid"] == rid for u in b["units"] if usable(u)]
    hits = sum(1 for u in us if any(r.search(subject_text(u["segs"])) for r in rx))
    return bool(us) and 2 * hits > len(us)


def stated_beside(st, view, chosen):
    """The sentences the other version's rulings state beside a sentence of its draft (chosen) that the wording classes
    count as that sentence's wordings (view.joined: each is a wording of a third sentence that stands with neither):
    two of the version's current rulings hold both, so each is a sentence of its own ("The removal statute is strictly
    construed." and then "Doubts concerning removal are to be construed against removal and in favor of remand to state
    court." in two of Judge Morgan's rulings; "Ambiguities are construed against removal ..." in a third)."""
    out = []
    for c in chosen:
        for h in view.joined.get(c, ()):
            if h == c or h in chosen or h in out or not view.version[h] or not usable(view.unit(view.version[h])):
                continue
            if sum(1 for r in view.cur_rids if r in st.where[c] and r in st.where[h]) >= 2:
                out.append(h)
    return out


# A sentence the alternative section takes back (lean_back(), or the version offered whole) is not a fragment of a
# citation read as a sentence ("n.l (5th Cir. 2004)."), a sentence with a footnote number run into the next sentence
# ("under Rules 401 and 402.36 A district court's ruling"), or the text of Rule 702 before its amendment ("stale").
ALT_FRAGMENT_RE = re.compile(r"^[“\"‘'(\[ ]*[a-z]")
ALT_GLUED_RE = re.compile(r"[\w)]\.\d{1,3} [“\"A-Z]")


def alt_addable(view, g):
    """Whether the alternative section can take back group g's sentence, which the subtraction left out: it is
    offerable() and none of ALT_FRAGMENT_RE, ALT_GLUED_RE, and the earlier text of Rule 702."""
    if not offerable(view, g):
        return False
    u = view.unit(view.version[g])
    text = prop_text(u["segs"])
    return not (u.get("stale") or ALT_FRAGMENT_RE.match(text) or ALT_GLUED_RE.search(text))


def lean_back(view, full, kept, before, ok=None):
    """The sentences kept of a section (full, in its order), with each sentence left out that the next sentence kept
    leans on (dangles() with its connective; before(g): the sentence right before g in its paragraph, else None; ok:
    whether a sentence can be taken back): "But when qualified immunity is involved ... a plaintiff has the additional
    burden to show that the violated right was 'clearly established'", which the draft states in other words, stays
    before "The touchstone of this inquiry"."""
    keep = set(kept)
    for g in reversed(full):
        if g in keep:
            h = before(g)
            if (h is not None and h not in keep and h in full and (ok is None or ok(h))
                    and dangles(opening(view, g, strip=False))):
                keep.add(h)
    return [g for g in full if g in keep]


THIN_SECTION = 3     # usable sentences: under this, the newest ruling's section can give way to the next ruling's (alt_paragraph())


def alt_paragraph(st, paras, extras):
    """The optional paragraph "alt": the judge's other current version of the section (st.alt_template: the sentences
    that version's draft would hold, assemble() on st.as_version(), in its order and words, with the sentences its
    rulings state beside them, stated_beside()), when that version is current (alt_current()); in one ruling's
    section, the section fallback_rank() ranks next; with a version and no other current version, the judge's newest
    section when it is of no version the draft follows (the next ruling's when the newest is a section for a special
    ground, special_section(), or holds under THIN_SECTION usable sentences and leaves under two beside the draft).
    One ruling's section is offered only when it states the standard (states_standard()). Left out: the draft's
    sentences, those another optional paragraph holds, and those that restate the draft (repeats_draft()), except a
    sentence the next sentence kept leans on (lean_back()); when less than half of the other version's sentences are
    left, the version is offered whole, with its own test first (Judge Ashe's preliminary-injunction section beside
    the draft's section on temporary restraining orders). The paragraph goes after the draft's last paragraph: its
    place in its own ruling says nothing of the draft's order. Returns the extra (with "view", the Standard whose
    wordings it uses) or None."""
    flat = [g for p in paras for g in p]
    covered = set()
    for g in flat:
        covered |= st.props[g]
    held = set(flat) | {g for e in extras for g in e["groups"]}
    view, full, label, n, one, para_of = st, [], ONE_ALT_LABEL, 0, None, {}
    alt_rids = st.alt_template if st.alt_template and alt_current(st, st.alt_template) else None
    if st.fb_rank:
        if len(st.fb_rank) > 1 and states_standard(st, st.fb_rank[1][0]):
            one, full, n = st.fb_rank[1][0], st.fb_rank[1][1], 1
    elif alt_rids:
        view = st.as_version(alt_rids)
        vparas = assemble(view, alt=False)[0]
        chosen = [g for p in vparas for g in p]
        para_of = {g: i for i, p in enumerate(vparas) for g in p}
        more = stated_beside(st, view, chosen)
        if more:
            r = view.order(chosen + more)
            for h in more:      # in the paragraph of the draft sentence before it in the judge's order
                i = r.index(h)
                para_of[h] = next((para_of[x] for x in reversed(r[:i]) if x in para_of), 0)
            chosen = r
        full = [g for g in chosen if st.groups[g]["reps"] & view.current]
        label, n = ALT_LABEL, len({st.copy[r] for r in alt_rids})
    elif st.template and st.reps:
        for rid in st.reps[:2]:
            if rid in st.template:
                break
            if special_section(st, rid):
                continue
            if states_standard(st, rid):
                one, full, n = rid, section_groups(st, rid), 1
                # a newest section of a sentence or two (under THIN_SECTION usable sentences) that leaves under two
                # beside the draft gives way to the next ruling's, when that ruling states the standard and is of no
                # version the draft follows (Judge Guidry's ruling of Mar. 27, 2026, two usable sentences on
                # arbitration, before the section of Jan. 30, 2026)
                if (rid == st.reps[0] and len(full) < THIN_SECTION
                        and sum(1 for g in full if g not in held and not repeats_draft(st, g, flat, covered)) < 2):
                    continue
            break
    full = [g for g in full if view.version[g] and usable(view.unit(view.version[g]))]
    gs = [g for g in full if g not in held and not repeats_draft(st, g, flat, covered)]
    if label == ALT_LABEL and len(gs) >= 2 and 2 * len(gs) < len(full):
        gs = [g for g in full if g in gs or alt_addable(view, g)]
    elif gs:
        def before(g):
            if one is None:
                i = full.index(g)
                return full[i - 1] if i and para_of.get(full[i - 1]) == para_of.get(g) else None
            w = st.where[g].get(one)
            if not w or not w[1]:
                return None
            units = st.blocks[w[0]]["units"]
            return units[w[1] - 1]["g"] if units[w[1] - 1]["para"] == units[w[1]]["para"] else None
        gs = lean_back(view, full, gs, before, lambda h: alt_addable(view, h))
    if len(gs) < 2 and not (gs and n == 1 and st.fb_rank):
        return None
    return {"key": "alt", "label": label, "after": len(paras) - 1,
            "n": max([n] + [shown_n(view, g) for g in gs]), "groups": gs, "view": view}


# Words of another procedure than the standard's: Supplemental Rule F(9) and the limitation action it governs, in a
# sentence of the § 1404(a) section ("As is the case with § 1404, district courts enjoy broad discretion in deciding
# whether to order a [venue] transfer under Rule F(9).", Judge Zainey's In re Magnolia Midstream, a limitation action).
OTHER_PROCEDURE_RE = re.compile(r"\bRule F\(\d+\)|\bSupplemental (?:Admiralty )?Rules?\b|\blimitation (?:of liability )?(?:action|proceeding)s?\b"
                                r"|\bLimitation of Liability Act\b"
                                # a civil rule as a bankruptcy rule applies it: "Federal Rule of Civil Procedure 59(a)(1)(B),
                                # made applicable to bankruptcies via Federal Rule of Bankruptcy Procedure 9023" (Judge
                                # Morgan's In re Coupel, a bankruptcy appeal)
                                r"|\b(?:made )?applicable (?:to|in) (?:bankruptc(?:y|ies)|(?:bankruptcy )?adversary proceedings)\b"
                                r"|\bBankruptcy Rule \d{4} incorporates\b", re.I)


def general_wordings(st, cls):
    """Of the wordings cls of one sentence, those that do not name a rule or statute of another procedure
    (OTHER_PROCEDURE_RE), when one does not: such a wording gives way to a general wording of the same place, as a
    wording with words of its own case does (case_bound()). Else all of cls."""
    keep = [g for g in cls if not OTHER_PROCEDURE_RE.search(prop_text(st.unit(st.version[g])["segs"]))]
    return keep or list(cls)


def recurs(st, g):
    """A draft sentence the judge states in two rulings or more: in the wording drafted, or in another wording
    counted with it (st.joined) that two rulings state. The newest ruling's wording of a sentence, drafted over an
    older wording of two rulings (recency_vote()), is still a sentence that recurs (Judge Milazzo's Rule 59(e) section
    of Aug. 27, 2026 beside the wording of 2022 and 2023)."""
    return max(st.sup[h] for h in st.joined.get(g) or (g,)) >= 2


def recency_vote(st, cls):
    """{group: vote} for alternative wordings of one sentence: each ruling that states one of them votes for the
    wordings it states, newest first, each vote weighing WORDING_DECAY times the vote of the ruling just newer, so the
    judge's newest rulings decide (Judge Lemelle's two newest rulings state Little v. Liquid Air in the place where
    three of April to June 2026 state Stauffer v. Gearhart: Little). A ruling more than VOTE_YEARS older than the
    newest ruling that states any of the wordings does not vote, unless it states that newest ruling's wording
    (fresh_reps())."""
    fresh = fresh_reps(st, cls)
    voters = sorted({r for g in cls for r in fresh[g]}, key=st.place.get)
    w = {r: WORDING_DECAY ** i for i, r in enumerate(voters)}
    return {g: sum(w.get(r, 0) for r in fresh[g]) for g in cls}


def assemble(st, alt=True, party_rule=True):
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
        # of alternative wordings of one sentence, the one the judge's newest rulings use (recency_vote), then the one
        # more current rulings use, then the newest; a wording with words of its own case (case_bound) gives way to a
        # general one
        if len(cls) > 1:
            plain = [g for g in cls if not case_bound(st, g, [h for h in cls if h != g])]
            if plain:
                cls = plain
            # so does a wording that names a rule of another procedure (Supplemental Rule F(9) in the § 1404(a) section)
            cls = general_wordings(st, cls)
        # a wording the current version's rulings state, when one does
        cls = [g for g in cls if st.csup[g]] or cls
        if len(cls) == 1:
            return cls[0]
        vote = recency_vote(st, cls)
        return max(cls, key=lambda g: (round(vote[g], 9), st.csup[g], st.last[g], st.sup[g], -g))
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
    classes = alt_classes(st, cands, contain=True)
    for i, cls in enumerate(classes):
        if enough(set().union(*(G[g]["reps"] for g in cls))) or stated_elsewhere(cls):
            chosen.append(best(cls))
            st.joined[chosen[-1]] = cls
        else:
            short.append(i)
    # wordings in one place of the judge's sections, each short of the draft alone
    for ks in slot_joins(st, classes, short):
        cls = [g for k in ks for g in classes[k]]
        if enough(set().union(*(G[g]["reps"] for g in cls))):
            chosen.append(best(cls))
            st.joined[chosen[-1]] = cls
    st.fb_rank = None
    # (a version the judge no longer uses, st.stale: the section of one of the newest rulings, not the sentences the
    # newest rulings of several versions happen to share)
    if len(chosen) < 2 or (st.stale and st.template is None):
        chosen = fallback(st)
    chosen = [g for g in chosen if not orphaned(st, g, chosen)]
    # two sentences of one rule the judge does not state together ("A motion under Rule 60(b) must be made within a
    # reasonable time." beside Rule 60(c)'s fuller wording): the one more current rulings state, then the fuller; of
    # two that quote one passage (same_quote()), the first in the judge's order
    drop = set()
    for i, a in enumerate(chosen):
        for b in chosen[i + 1:]:
            if a not in drop and b not in drop and same_rule(st, a, b):
                drop.add(min((a, b), key=lambda g: (st.csup[g], st.sup[g], len(st.words[g]), -g)))
    pos = None
    for i, a in enumerate(chosen):
        for b in chosen[i + 1:]:
            if a not in drop and b not in drop and same_quote(st, a, b):
                if pos is None:
                    pos = {g: k for k, g in enumerate(st.order([g for g in chosen if g not in drop]))}
                drop.add(max((a, b), key=lambda g: pos.get(g, -1)))     # the quotation again, later in the section
    chosen = [g for g in chosen if g not in drop]
    # one ruling's section: with fewer than MIN_RECUR sentences the judge states in two rulings or more, the draft is
    # the section fallback() picks, whole, and nothing from the other rulings (they are offered: alt_paragraph())
    if st.fb_rank is None and sum(1 for g in chosen if recurs(st, g)) < MIN_RECUR:
        fb = fallback(st)
        chosen = [g for g in fb if not orphaned(st, g, fb)]
    moved = set()
    # (not when the judge's sections do not repeat: the draft is then one ruling's section as the judge wrote it)
    recur = sum(1 for g in chosen if recurs(st, g)) >= MIN_RECUR
    off = party_subject_sentences(st, chosen) if party_rule and recur else set()
    if off:
        before = set(chosen)
        chosen = [g for g in chosen if g not in off]
        chosen = [g for g in chosen if not orphaned(st, g, chosen)]
        moved = before - set(chosen)

    # a sentence that only answers the one before it goes when the draft does not hold that sentence right before it
    chosen = answered(st, chosen)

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
    seealso, weak, chosen_set = {}, {}, set(chosen)
    vprops = {g: set(ck.match(st.topic, st.unit(st.version[g])["text"])) for g in chosen}
    top = sorted(auth_n.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_AUTH]
    for key, n in top:
        if key in in_draft or n < max(2, TOP_AUTH_SHARE * st.N):
            continue
        # another wording of a draft sentence that cites the authority itself (not inside a parenthetical); of several
        # such sentences, the one the most of the judge's rulings cite it for (Judge Fallon's Manguno: the removal
        # statute's strict construction, not the one ruling's limited-jurisdiction sentence)
        cands = []
        for g in chosen:
            seg, rids, plain, hits = None, set(), 0, []
            vu = st.unit(st.version[g])
            vq = quoted_run(vu)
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
                x = next((s for s in u["segs"] if isinstance(s, dict) and s.get("c") == key and s.get("f") != "I"), None)
                if x is not None:
                    seg = seg or x
                    rids.add(st.copy.get(st.blocks[bi]["rid"], st.blocks[bi]["rid"]))
                    plain += 1 if cites_plain(u, x, vq) else 0
                    hits.append((bi, ui))
            if seg is not None:
                cands.append((len(rids), -len(cands), g, seg, plain * 2 >= len(rids), hits))
        if cands:
            n_here, _k, g, seg, plain, hits = max(cands, key=lambda c: (c[0], c[1]))
            add = {k: v for k, v in seg.items() if k in ("c", "pin")}
            # the page most of those rulings give it for the sentence (Judge Africk's Matsushita: 587 in his rulings
            # that state the nonmovant's burden, 586 in the one ruling read first)
            votes = pin_votes(st, hits, key)
            if votes:
                add["pin"] = sorted(votes.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))[0][0]
            add["pin"] = own_rule_pin(st, key, st.words[g], vprops[g]) or add.get("pin") or ""
            keep = [t for t in (seg.get("tail") or []) if isinstance(t, str) and WEIGHT_PAREN_RE.fullmatch(t.strip())]
            if keep:
                add["tail"] = keep
            if plain:
                add["plain"] = 1     # the judge cites it for the sentence with no signal (Judge Morgan's Little)
            # the judge cites the authority for another sentence, outside the draft, in more than twice as many
            # rulings: it goes to the draft sentence that states that sentence's rule when there is one (below), and
            # here only when there is none (Judge Fallon's Manguno: strict construction in 8 rulings, the
            # limited-jurisdiction sentence in one)
            if cited_elsewhere(st, key, chosen_set) > 2 * n_here:
                weak[key] = (g, add)
                continue
            seealso.setdefault(g, []).append(add)
            in_draft.add(key)

    # an authority the judge cites most for a rule that a draft sentence states in other words (the checklist's
    # proposition, standards_checklist.py): "see also" on that sentence ("accept all well-pleaded facts as true ...
    # Spivey; see also Lovick", where the judge's older form of the section cites Lovick for the rule)
    def fall(key):
        # no draft sentence states the rule the judge cites the authority for most: the sentence one ruling cites it for
        if key in weak:
            g, add = weak[key]
            seealso.setdefault(g, []).append(add)
            in_draft.add(key)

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
            fall(key)
            continue
        hp = set(ck.match(st.topic, st.unit(st.version[best])["text"]))
        if not hp:
            fall(key)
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
            fall(key)
            continue
        add = {k: v for k, v in bseg.items() if k in ("c", "pin")}
        votes = pin_votes(st, G[best]["members"], key)
        if votes:
            add["pin"] = sorted(votes.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0]))[0][0]
        add["pin"] = (own_rule_pin(st, key, st.words[pick], vprops[pick]) or rule_pin(st.topic, key, st.words[pick])
                      or add.get("pin") or "")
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
        adds.sort(key=lambda a: (not a.get("plain"), cite_rank(a["c"])))
    # Subsequent history (rule 10.7) the judge's rulings give an authority the draft cites, where the wording chosen
    # gives none: the draft's first citation of it carries it (Judge Papillion's Crane v. City of Arlington, "abrogated
    # on other grounds by Tuttle v. Gallegos" three times in her newest qualified-immunity ruling).
    seen = set()
    for g in st.order(chosen):
        for x in st.unit(st.version[g])["segs"]:
            if not (isinstance(x, dict) and x.get("c")):
                continue
            key = x["c"]
            tails = [t for t in x.get("tail") or [] if isinstance(t, dict)]
            if key not in seen and x.get("f") != "I" and not any(t.get("h") for t in tails):
                hist = history_of(st, key)
                if hist:
                    seealso.setdefault(g, []).append({"hist": key, "tail": hist})
                    in_draft.update(c["c"] for c in hist["c"] if c.get("c"))
            seen.add(key)
            for t in tails:
                seen.update(c.get("c") for c in t.get("c") or [] if isinstance(c, dict))
        seen.update(a["c"] for a in seealso.get(g, []) if a.get("c"))

    order = lean_close(st, st.order(chosen))
    brk = st.breaks(order)
    paras = []
    for g, b in zip(order, brk):
        if b or not paras:
            paras.append([])
        paras[-1].append(g)
    # the draft's first sentence, when its wording leans on a sentence before it in its first clause ("28 U.S.C.
    # \u00a7 1404(a), in turn, instructs"), takes a wording of the same sentence that stands alone ("28 U.S.C. \u00a7 1404(a)
    # provides:"), the one the judge's newest rulings use
    if paras and st.version[paras[0][0]] and MID_CONNECTIVE_RE.match(opening_text(st.unit(st.version[paras[0][0]]))):
        g = paras[0][0]
        steady = [m for m in st.groups[g]["members"] if usable(st.unit(m)) and not flawed(st.unit(m))
                  and not MID_CONNECTIVE_RE.match(opening_text(st.unit(m)))]
        if steady:
            st.version[g] = steady[0]
    extras = optional(st, set(order), paras)
    top_extra = most_cited(st, set(order), paras, extras, auth_n, in_draft)
    if top_extra:
        extras.append(top_extra)
    settle_options(st, paras, extras)
    if moved - {g for e in extras for g in e["groups"]}:
        # a sentence the party rule takes from the draft that no optional paragraph offers stays in the draft
        return assemble(st, alt=alt, party_rule=False)
    if alt:
        other = alt_paragraph(st, paras, extras)
        if other:
            extras.append(other)
    return paras, extras, auth_n, in_draft, seealso


COURT = {}      # build(): every judge's sections, for rule_pin()
SEE_PIN_WORDS = 0.3
OWN_PIN_WORDS = 0.2


def quoted_run(u):
    """The letters and digits of a unit's words inside quotation marks, run together ("" when it quotes nothing)."""
    return _NOT_ALNUM.sub("", " ".join(QUOTED_RE.findall(prop_text(u["segs"]))).lower())


def cites_plain(u, x, vq):
    """True when unit `u` cites segment `x` for its sentence with no signal and, where the draft's wording of the
    sentence quotes (`vq`, its quoted_run()), `u` quotes the same words. An authority the judge cites for the sentence
    without its quotation marks, or for other quoted words, is not a source of the draft's quotation: it joins under
    "see also" (Judge Fallon's Manguno after the Kokkonen quotation; Judge Vitter's Namer after the S. Snow one)."""
    if x.get("sig") or signal_at_end(u["segs"][:u["segs"].index(x) + 1]):
        return False
    return not vq or quoted_run(u) == vq


def cited_elsewhere(st, key, chosen):
    """The most rulings (sets of copies) in which one sentence of the judge's outside the draft (`chosen`, its
    groups) cites authority `key` itself, not by Id."""
    most = 0
    for h, G in enumerate(st.groups):
        if h in chosen:
            continue
        reps = {st.copy.get(st.blocks[bi]["rid"], st.blocks[bi]["rid"]) for bi, ui in G["members"]
                if any(isinstance(x, dict) and x.get("c") == key and x.get("f") != "I" for x in st.blocks[bi]["units"][ui]["segs"])}
        most = max(most, len(reps))
    return most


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


def own_rule_pin(st, key, words, props=()):
    """The page the judge's own rulings on the standard give `key` for the rule a draft sentence states: the page most
    of the judge's sentences that state the rule cite it to (a sentence states the rule when it shares SEE_PROPS of the
    draft sentence's propositions of the checklist and OWN_PIN_WORDS of its words, or SEE_PIN_WORDS of its words
    alone; Judge Fallon's sentence on the order of the two prongs, Pearson at 236, shares a proposition and few words
    with his sentence on what the immunity shields), one vote for each set of copies.
    Judge Africk cites Matsushita at 587 for the nonmovant's specific facts in 62 sections ("the nonmoving party must
    come forward with specific facts"), and at 586 in the three that use the draft's wording; the court's rulings
    together give 586, the page of "metaphysical doubt". None when no sentence of the judge's that cites it states
    the rule."""
    props = set(props)
    votes, best, seen = collections.Counter(), {}, set()
    for b in st.blocks:
        rep = st.copy.get(b["rid"], b["rid"])
        for u in b["units"]:
            pins = [x["pin"].strip() for x in u["segs"]
                    if isinstance(x, dict) and x.get("c") == key and x.get("f") != "I" and (x.get("pin") or "").strip()]
            if not pins:
                continue
            j = jaccard(words, content_words(prop_text(u["segs"])))
            if j < SEE_PIN_WORDS:
                up = set(ck.match(st.topic, u["text"])) if props and j >= OWN_PIN_WORDS else set()
                if not (props & up) or len(props & up) < SEE_PROPS * len(props | up):
                    continue
            for pin in pins[:1]:
                if (rep, pin) not in seen:
                    seen.add((rep, pin))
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
    return {"key": "cited", "label": "Authorities the judge cites most", "after": option_after(st, paras, groups),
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
    ("trialburden", "The movant's burden at trial", re.compile(r"(?:moving party|movant) (?:(?:will|also|itself|ultimately) )*(?:bears?|carries) the burden (?:of proof )?at trial|on which the (?:moving party|movant) (?:(?:will|also|itself|ultimately) )*(?:bears?|carries)|burden of proof at trial(?=[^.]{0,80}\bmov)", re.I), None),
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
    ("outside", "Matters outside the pleadings", re.compile(r"outside (?:of )?the pleadings?|beyond the pleadings|12\(d\)|convert(?:ed|s|ing)? (?:the|a|it|that) (?:Rule 12\(b\)\(6\) )?(?:motion )?(?:in)?to"
                                                         r"|\b(?:limit|confine)s? itself to the (?:contents of the )?(?:pleadings?|complaint)|\blimited to the contents of the pleadings?"
                                                         r"|documents attached to (?:either )?(?:a|the) motion to dismiss"
                                                         r"|\blimited to the complaint,? (?:and )?(?:any )?documents attached", re.I),
     {"r12b6", "r12c", "r12b1", "r12b2", "r12b3", "r12b5", "r12e", "r12f", "r9b", "amend"}),
    ("notice", "Judicial notice", re.compile(r"judicial notice|public record", re.I), None),
    ("amend", "Leave to amend", re.compile(
        r"leave to amend|\b15\(a\)|opportunity to (?:amend|cure|replead)|\bbest case\b"
        r"|\b(?:amendment|amend|amended (?:complaint|pleading))\b[^.]{0,80}\bfutil|\bfutil(?:e|ity)\b[^.]{0,60}\bamend", re.I), None),
    ("bench", "Bench trial", re.compile(r"bench trial|non-?jury (?:trial|case)|sitting without a jury", re.I), None),
    ("tro", "Temporary restraining orders", re.compile(r"temporary restraining orders?|\bTROs?\b|65\(b\)", re.I), {"injunction"}),
    ("convention", "The New York Convention", re.compile(
        r"\bConvention\b(?! on (?:the )?Rights)|Foreign Arbitral Awards|9 U\.S\.C\. §§? ?20[1-8]\b", re.I), {"arbitration"}),
    ("officer", "Federal officer removal", re.compile(r"(?<![\d.])1442\b|federal officer|color of (?:federal )?office\b", re.I), {"remand"}),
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
    r"|^The [Rr]ule\b(?!\s+(?:of|that|is\s+well|against|in|for|on|under|requiring|governing)\b|\s+\d)"   # not "The rule against claim splitting", "The Rule 56(d) movant"
    r"|^It\b(?!\s+is\s+(?:well|long|axiomatic|clear|settled|true|black[- ]letter|beyond|undisputed|important|necessary|"
    r"appropriate|proper|generally|also well|the (?:movant|moving|plaintiff|defendant|party|burden|province|duty|role|"
    r"function|court|law|rule|policy)|not (?:the|enough|necessary|sufficient|uncommon|unusual|unreasonable))\b)"
    r"|^(?:On the other hand|In contrast|By contrast|Conversely|Otherwise|Nor|Instead|Again|Even then|Even so|As such|"
    r"In that case|In such (?:a )?cases?|In those cases|In either case|In both cases|To that end|For that reason|"
    r"For these reasons|That is|Put differently|Stated differently|In other words|Likewise|Similarly|"
    r"(?:Second|Third|Fourth|Fifth)(?=,)|Finally|Lastly|Next|Then|Thus|Therefore|Accordingly|Consequently|Hence|Moreover|Furthermore|"
    r"Additionally|Also|Still|But|And|Yet|However|Nevertheless|Nonetheless|Indeed|Further|Rather|In addition|"
    r"In short|In sum|Of course|Notably|Importantly|In fact|In particular|Specifically|For example|For instance|In turn|"
    r"At the same time|Put another way|Said differently|Stated another way|In this regard|To be sure)\b"
    # a pronoun or an ellipsis in the opening clause: "If they are, the Court can “disregard” their Louisiana citizenship"
    # (Judge Long), "If so, then the second inquiry is ...", "When filed after, the motion falls under Rule 60(b)."
    r"|^(?:If|When|Where|Once|Because|Although|Though|While|Unless|Until|Since)\s+(?:they|he|she|so|not)\b"
    r"|^(?:If|When|Once|Where)\s+(?:filed|made|served|brought|raised|done|decided)\s+(?:after|before|later|earlier|thereafter|so)\s*,")
# a connective set off in a sentence's first clause ("28 U.S.C. \u00a7 1404(a), in turn, instructs"; "The rule, however,")
MID_CONNECTIVE = (r"^(?:[^.;:“\"]|(?<=[A-Z])\.){0,90}?(?<!\band)(?<!\bor),\s+(?:however|though|then|instead|too|therefore|"
                  r"thus|moreover|nevertheless|nonetheless|in turn|further|furthermore|additionally|likewise|similarly|"
                  r"accordingly|consequently|conversely|in addition|in other words|by contrast|in contrast|as such)\s*,")
MID_CONNECTIVE_RE = re.compile(MID_CONNECTIVE)


def opening_text(u):
    return prop_text(u["segs"]).lstrip("“\"‘'([ ")
DANGLE_ANY_RE = re.compile(
    MID_CONNECTIVE +
    r"|^(?!(?:If|When|Where|Once|Because|Although|Though|While|Unless|Until|Before|After|Since|Whether|Even if|"
    r"Even though|Whenever|Wherever)\b)[^.;“\"]{0,80}?,\s+(?:it|they|he|she)\s+(?!is\s+(?:well|long|clear|settled|axiomatic))"
    r"|^[^.]{0,80}?\bsuch\s+(?!(?:as|that)\b)[a-z]"
    r"|^[^.]{0,200}?\b(?:these|those)\s+(?!(?:who|whom|whose|which|that|of|in|with|at|on|for|from|to)\b)[a-z]"
    r"|^[^.]{0,60}?(?:\bthis|\b(?i:of|to|in|on|with|for|by|under|from|at|upon|given|despite|meets?|meeting|satisf(?:y|ies|ied)"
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


def repeats_draft(st, g, flat, covered, rx=None, tied=False):
    """Whether group g repeats a draft sentence: another wording of one (st.alternative), most of its words
    (DUP_WORDS), or every proposition of the checklist it states with a third of its words (ALT_WORDS), or with
    SAME_RULE_WORDS of the words of a draft sentence stating one of those propositions, or with an authority of a
    draft sentence stating one of them (authorities()). A sentence on an optional subject (rx: its words are in it; or
    tied: it leans on the paragraph's sentence before it) adds the subject's own rule to the general one: by its
    words it repeats only a draft sentence on the subject ("On a motion to remand, in particular, the removing party
    bears the burden of establishing the citizenship of relevant parties" beside "The removing party bears the burden
    of demonstrating that federal jurisdiction exists")."""
    for h in flat:
        if st.alternative(g, h) or jaccard(st.words[g], st.words[h]) >= DUP_WORDS:
            return True
    if st.props[g] and st.props[g] <= covered:
        # every rule it states stands in the draft, and a draft sentence stating one of them cites its authority
        # (Little v. Liquid Air for the nonmovant's burden in Judge Vitter's older template; Celotex at 323)
        if rx is not None and tied:
            flat = [h for h in flat if rx.search(subject_text(st.unit(st.version[h])["segs"]))]
        A = authorities(st, g)
        if A and any(st.props[g] & st.props[h] and A & authorities(st, h) for h in flat):
            return True
        if rx is not None and rx.search(subject_text(st.unit(st.version[g])["segs"])):
            flat = [h for h in flat if rx.search(subject_text(st.unit(st.version[h])["segs"]))]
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
RUN_PARAS = 4
RUN_MAX = 14
# Two sentences the same rulings hold one right after the other: SAME_SHARE of the rulings that state each.
SAME_SHARE = 0.75
# A sequence word that only marks the section's last paragraph: at the start of the judge's paragraph it leans on
# nothing, and the writer takes it off ("Finally, a party moving for summary judgment is not entitled ...").
CLOSING_SEQUENCE_RE = re.compile(r"^[“\"‘' ]*(?:Finally|Lastly)\b")


def stands_before(st, h, f, least=2, share=SAME_SHARE):
    """Whether the same rulings hold group h's sentence right before group f's, in one paragraph or across a paragraph
    break: in share (SAME_SHARE) of the rulings that state h and of the rulings that state f (least of them at least)."""
    n = sum(1 for rid, (bi, ui) in st.where[h].items() if st.where[f].get(rid) == (bi, ui + 1))
    return n >= least and n >= share * len(st.where[h]) and n >= share * len(st.where[f])


# A sentence goes on with a run it shares no subject word with when it shares RUN_TIE_WORDS content words with the
# run's last two sentences ("conversion to summary judgment" after "converted into a motion for summary judgment").
RUN_TIE_WORDS = 2


def subject_props(st, rx):
    """The rules of the checklist that the judge's sentences on a subject (rx) state."""
    memo = st.__dict__.setdefault("_subject_props", {})
    if rx.pattern not in memo:
        out = set()
        for g in range(len(st.groups)):
            if st.version[g] and st.props[g] and rx.search(subject_text(st.unit(st.version[g])["segs"])):
                out |= st.props[g]
        memo[rx.pattern] = out
    return memo[rx.pattern]


ITEM_OPEN_RE = re.compile(r"^[“\"‘' ]*\(\w{1,3}\)\s")
# The text layer of some rulings gives a dash as the letter B: "the facts in controversy B preferably in the removal
# petition, but sometimes by affidavit B that support a finding of the requisite amount".
DASH_SLIP_RE = re.compile(r"(?<=[a-z])\s+B\s+(?=[a-z])")


def dash_slip(text):
    """Whether a sentence's text gives a pair of dashes as the letter B (DASH_SLIP_RE twice)."""
    return len(DASH_SLIP_RE.findall(text)) >= 2


def paragraph_before(st, units, k, first, rx, others, used, taken, flat, covered):
    """The judge's paragraph that ends at units[k], whole, as the groups an optional paragraph on the subject (rx)
    takes before its first sentence (group first), else None: the same rulings hold its sentences one right after the
    other and then first (stands_before()), one of its sentences is on the subject, and every sentence of it can stand
    in the paragraph (recurring, offerable(), no block quotation, in no draft or option, on no other subject, no repeat
    of the draft); its own first sentence does not lean on the one before it."""
    para, gs = units[k]["para"], []
    while k >= 0 and units[k]["para"] == para:
        gs.insert(0, units[k]["g"])
        k -= 1
    if len(set(gs)) != len(gs) or not all(st.version[h] for h in gs):
        return None
    # the judge's rulings hold the paragraph, sentence after sentence, and then this one: half of the rulings that
    # state each (LEAD_SHARE, two at least), since one ruling words a sentence of the paragraph otherwise and another
    # states the subject's sentence alone ("In Luckett v. Delta Airlines, Inc., the Fifth Circuit summarized the
    # analytical framework ..." and the two sentences after it, before Gebbia's, in two of Judge Zainey's four rulings)
    if not all(stands_before(st, a, b, share=LEAD_SHARE) for a, b in zip(gs, gs[1:] + [first])):
        return None
    on = False
    for h in gs:
        # (a block quotation stands in it when it cites its authority: "As the Fifth Circuit explained: 'The defendant
        # may make this showing in either of two ways ...'")
        if h in used or h in taken or st.sup[h] < 2 or (st.unit(st.version[h]).get("block") and not cites_any(st.unit(st.version[h]))):
            return None
        text = subject_text(st.unit(st.version[h])["segs"])
        mine = bool(rx.search(text))
        if (any(r.search(text) for r in others) and not mine) or not offerable(st, h) or repeats_draft(st, h, flat, covered):
            return None
        on = on or mine
    # a sentence whose text carries a letter for a dash (dash_slip()) is left out when the next sentence does not
    # lean on it
    seq = gs + [first]
    for i in range(len(gs) - 1, -1, -1):
        if dash_slip(prop_text(st.unit(st.version[gs[i]])["segs"])):
            if dangles(opening(st, seq[i + 1], strip=False)):
                return None
            del gs[i], seq[i]
    if not gs:
        return None
    head = prop_text(st.unit(st.version[gs[0]])["segs"])
    # not a paragraph that opens inside a list or a quoted statute ("(g) Where the civil action ...")
    if not on or dangles(opening(st, gs[0])) or SEQUENCE_RE.match(head) or ITEM_OPEN_RE.match(head):
        return None
    return gs


def core_wanted(st):
    """The rules of the checklist the judge's sentences state in CORE_SHARE of the judge's recent rulings on the
    standard (two at least): the rules "Other rules the judge states" offers when the draft leaves them out."""
    stated = collections.defaultdict(set)
    for g in range(len(st.groups)):
        if st.version[g]:
            for p in st.props[g]:
                stated[p] |= st.groups[g]["reps"] & st.recent
    least = max(2, math.ceil(CORE_SHARE * st.K))
    return {p for p, rs in stated.items() if len(rs) >= least}


def continues_draft(st, g, used):
    """Whether group g's sentence, in the judge's newest current ruling, stands right after a draft sentence (used) in
    that sentence's paragraph: the second half of a pair whose first half the draft states."""
    w = st.where[g].get(st.cur_rids[0]) if st.cur_rids else None
    if not w or not w[1]:
        return False
    units = st.blocks[w[0]]["units"]
    return units[w[1] - 1]["g"] in used and units[w[1] - 1]["para"] == units[w[1]]["para"]


def goes_on(st, out, h, u):
    """Whether group h's sentence (unit u) goes on with the run out, though it has no word of the subject: the same
    rulings hold it right after the run's last sentence (stands_before()), it shares RUN_TIE_WORDS content words with
    the run's last two sentences, and, when one ruling alone states it, it cites its authority."""
    if not out or not st.version[h] or not stands_before(st, out[-1], h, least=1):
        return False
    if st.sup[h] < 2 and not cites_any(u):
        return False
    near = set().union(*(_stems(st.words[x]) for x in out[-2:]))
    return len(_stems(st.words[h]) & near) >= RUN_TIE_WORDS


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
    out, lead, back, safe = [g], None, 0, None
    k = ui - 1
    while True:
        # a sequence word the writer strips ("Second, the Court may consider ...") still leans on the item before
        first = prop_text(st.unit(st.version[out[0]])["segs"])
        leans = dangles(opening(st, out[0])) or bool(SEQUENCE_RE.match(first))
        if k < 0 or units[k]["para"] != para:
            # "Finally," at the start of the judge's own paragraph marks the section's last paragraph only
            if leans and not dangles(opening(st, out[0])) and CLOSING_SEQUENCE_RE.match(first):
                leans = False
            if leans:
                if safe is None:
                    return None, None
                out = safe      # the sentence taken before the run leans on one no paragraph can have: the run without it
                break
            # the judge's paragraph before, whole, when it is on the subject and the same rulings hold it right
            # before this one (Judge Brown's first paragraph on the amount in controversy)
            if k >= 0 and len(out) < RUN_MAX:
                before = paragraph_before(st, units, k, out[0], rx, others, used, taken, flat, covered)
                if before and not set(before) & set(out):
                    out = before + out
            break
        u = units[k]
        h = u["g"]
        text = subject_text(u["segs"])
        on = bool(rx.search(text))
        # the sentence right before: one that states no rule of the checklist and leads into it in most of its
        # rulings, or one the same rulings hold right before it that states a rule the subject's sentences state (the
        # burden shift before "Speculative theories cannot defeat a motion for summary judgment" in ten of Judge
        # Long's rulings); a rule of its own belongs to the draft or to "Other rules the judge states"
        co = (not (leans or on) and back < BACK_MAX and h not in used and bool(st.version[h])
              and not any(r.search(text) for r in others)
              and (leads_into(st, h, out[0]) if not st.props[h] else
                   st.props[h] <= subject_props(st, rx) and stands_before(st, h, out[0])))
        if not (leans or on or co):
            break
        if leans and not on and any(r.search(text) for r in others):
            if safe is None:
                return None, None       # the sentence it leans on is on another subject
            out = safe
            break
        if h in used:
            if leans:
                lead = h
            break
        ok = h not in taken and h not in out and offerable(st, h) and not repeats_draft(st, h, flat, covered)
        # a sentence of one ruling stands before the run, as after it, when it is on the subject and cites its
        # authority ("A facial attack focuses solely on the allegations in the complaint ..." before "In the case of
        # a facial attack, ..." in Judge Africk's newest ruling)
        lone = st.sup[h] < 2 and not (on and cites_any(u) and not CASE_FRAME_RE.match(opening(st, h)))
        if not ok or lone:
            if leans:
                if safe is None:
                    return None, None   # it leans on a sentence of one ruling ("Because plaintiff is a pro se litigant")
                out = safe
            break
        if co and safe is None:
            safe = list(out)        # the run as it stands without the sentences taken before it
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
        # the same rulings hold it right after the run's last sentence: it goes on with the run though it has no word
        # of the subject ("If conversion to summary judgment is appropriate, the Court must notify the parties ...");
        # a sentence of one ruling, when it cites its authority
        same = not gap and goes_on(st, out, h, u)
        # a sentence of one ruling stands in the run when it is on the subject (Olmstead's broad construction of the
        # federal officer removal statute; Hale v. King on leave to amend a pro se complaint)
        # a sentence that leans on the run's sentence before it carries on that sentence's subject ("Rather, its
        # burden remains the same as if the motion was opposed" after the sentence on an unopposed motion)
        tied = not gap and bool(st.version[h]) and dangles(prop_text(st.unit(st.version[h])["segs"]))
        ok = (usable(u) and (st.sup[h] >= 2 or bool(rx.search(text)) or same) and h not in out and offerable(st, h)
              and not repeats_draft(st, h, flat, covered, rx if tied else None, tied))
        if u["para"] != para:
            # the judge's next paragraph continues the paragraph when it opens on the subject with a sentence that
            # can stand here (RUN_PARAS paragraphs at most)
            if not (ok and paras_in < RUN_PARAS and rx.search(prop_text(u["segs"]))
                    and not (gap and dangles(prop_text(st.unit(st.version[h])["segs"])))):
                break
            para, gap, paras_in = u["para"], False, paras_in + 1
        elif paras_in > 1 and not (rx.search(text) or dangles(prop_text(u["segs"])) or same):
            break       # in a paragraph the run went on into, a sentence off the subject ends it
        if ok and gap and dangles(prop_text(st.unit(st.version[h])["segs"])):
            break
        if ok:
            out.append(h)
        gap = not ok        # whether the sentence just before the next one is left out
        k += 1
    if len(out) < RUN_MAX:
        out = run_more(st, out, rx, others, used, taken, flat, covered, lead)
    return out, lead


def run_more(st, out, rx, others, used, taken, flat, covered, lead=None):
    """The run out with the sentences the subject's other rulings state in it: each recurring usable sentence that
    stands, in LEAD_SHARE of the rulings that state a sentence of the run (two at least), among the run's sentences or
    right after them while they stay on the subject (the paragraph's end, a draft sentence, a sentence of another
    optional paragraph or on another subject ends it; RUN_PARAS paragraphs), in the judge's order; RUN_MAX sentences
    at most. Judge Vance's pro se rulings go on from Jones v. Alfred to Johnson v. Atkins, which the newest one does
    not state."""
    cohort = [r for r in st.reps if any(r in st.where[h] for h in out)]
    if len(cohort) < 2:
        return out
    need = max(2, math.ceil(LEAD_SHARE * len(cohort)))
    count = collections.Counter()
    for rid in cohort:
        pos = [st.where[h][rid] for h in out if rid in st.where[h]]
        bi = pos[0][0]
        idx = [ui for b, ui in pos if b == bi]
        units = st.blocks[bi]["units"]
        lo, hi = min(idx), max(idx)
        para, paras_in, seen = units[lo]["para"], 1, set()
        for k in range(lo, len(units)):
            u = units[k]
            h = u["g"]
            if k > hi:
                text = subject_text(u["segs"])
                if h in used or h in taken or (any(r.search(text) for r in others) and not rx.search(text)):
                    break
                if u["para"] != para:
                    if paras_in >= RUN_PARAS or not rx.search(text):
                        break
                    para, paras_in = u["para"], paras_in + 1
            if h not in out:
                seen.add(h)
        count.update(seen)
    add = []
    for h in sorted(count, key=lambda x: (-count[x], x)):
        if count[h] < need or h in used or h in taken or not st.version[h] or st.sup[h] < 2:
            continue
        u = st.unit(st.version[h])
        if not usable(u) or not offerable(st, h) or repeats_draft(st, h, flat, covered):
            continue
        text = subject_text(u["segs"])
        if (any(r.search(text) for r in others) and not rx.search(text)) or dash_slip(prop_text(u["segs"])):
            continue
        if any(st.alternative(h, x) or jaccard(st.words[h], st.words[x]) >= DUP_WORDS for x in out + add):
            continue
        add.append(h)
        if len(out) + len(add) >= RUN_MAX:
            break
    if not add:
        return out
    r = st.order(out + add)
    res = list(out)
    for h in sorted(add, key=r.index):
        i = 0
        for j, x in enumerate(res):
            if r.index(x) < r.index(h):
                i = j + 1
        if i == 0 and (lead is not None or dangles(opening(st, h, strip=False))):
            i = 1               # the run's first sentence stays first: it leans on the draft, or the new one leans
        res.insert(i, h)
    return res


def option_breaks(st, groups):
    """The sentences of an optional paragraph that start a paragraph of their own: where most of the judge's rulings
    that hold the two sentences one right after the other start a new paragraph between them (the newest decides a
    tie): Judge Ashe's federal officer removal paragraph is three paragraphs."""
    out = set()
    for a, b in zip(groups, groups[1:]):
        votes = []
        for rid in st.reps:                   # newest first
            v = st._break_at(a, b, rid, groups)
            if v is not None:
                votes.append(v)
        if votes and (2 * sum(votes) > len(votes) or (2 * sum(votes) == len(votes) and votes[0])):
            out.add(b)
    return out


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
        others = [r for k, _l, r in subjects if k != key and k not in RELATED_SUBJECTS.get(key, ())]
        # the other subjects that have sentences of their own to offer
        rivals = [r for k, _l, r in subjects if k != key and k not in RELATED_SUBJECTS.get(key, ())
                  and any(h not in taken for h in by.get(k, ()))]
        # the sentences on the subject in the order they are tried, each its wordings in the order they are tried;
        # the next wording when a wording's paragraph cannot stand (its first sentence leans on a sentence no
        # paragraph can have)
        found = None
        for ws in option_classes(st, gs, least, rivals, used):
            for g in ws:
                if g in taken:
                    continue
                groups, lead = extra_run(st, g, rx, others, used, taken, flat, covered)
                if groups:
                    found = (groups, lead)
                    break
            if found:
                break
        if found:
            groups, lead = found
            taken.update(groups)
            out.append({"key": key, "label": label, "after": option_after(st, paras, groups, lead, general=False),
                        "n": max(shown_n(st, h) for h in groups), "groups": groups})
    core = core_rules(st, used, paras, out)
    if core:
        out.append(core)
    order_options(st, paras, out)
    return out


def option_classes(st, gs, least, rivals=(), used=()):
    """The sentences of groups gs on one subject, their alternative wordings together (a class of st.alternative)
    when least rulings or more state one, each a list of its wordings: first the sentence the judge's current and
    recent rulings repeat most (pool_share(); Judge Lemelle's thirteen rulings that the Court is "limited to the
    contents of the pleadings" before three that it "must limit itself to" them), then the newest; a sentence framed
    on the case before the court ("Because plaintiff is a pro se litigant, ...") last, and before the pool's count a
    sentence that also states another subject with sentences of its own to offer (rivals: "the amount in controversy
    must exceed $75,000, and there must be complete diversity" gives way, for diversity, to Judge Vance's twelve
    rulings on parties of one state). Within a sentence, a wording two rulings or more state before one ruling's
    newer wording, then the wording of the recent rulings, then the newest."""
    reps = []
    for cls in alt_classes(st, gs):
        n = len(set().union(*(st.groups[g]["reps"] for g in cls)))
        # a sentence the newest ruling states right after a draft sentence, in a version the judge has used twice,
        # stands for half of the version (the movant who carries the burden of proof at trial, after the nonmovant
        # who does, in the newer of Judge Africk's two current rulings)
        half = (getattr(st, "M", 0) == 2 and bool(getattr(st, "template", None)) and not getattr(st, "fb_rank", None)
                and any(continues_draft(st, g, used) for g in cls)
                and not set().union(*(st.props[g] for g in cls)) & core_wanted(st))
        if n < least and not half:
            continue
        # (the rulings that count for a wording: those within VOTE_YEARS of the sentence's newest copy, fresh_reps())
        fresh = fresh_reps(st, cls)
        ws = sorted(cls, key=lambda x: (not CASE_FRAME_RE.match(opening(st, x)),
                                        len(fresh[x]) >= 2, len(fresh[x] & st.recent), st.last[x], st.sup[x], -x), reverse=True)
        solo = not any(r.search(subject_text(st.unit(st.version[x])["segs"])) for x in cls for r in rivals)
        reps.append((ws, n, max(st.last[x] for x in cls), pool_share(st, cls), solo))
    reps.sort(key=lambda r: (not CASE_FRAME_RE.match(opening(st, r[0][0])), r[4], r[3], r[2], r[1], -r[0][0]),
              reverse=True)
    return [r[0] for r in reps]


def pool_share(st, cls):
    """(current rulings, recent rulings) that state a sentence of the wordings cls."""
    reps = set().union(*(st.groups[g]["reps"] for g in cls))
    return (len(reps & st.current), len(reps & st.recent))


def shares_ruling(st, groups, flat):
    """Whether one of the judge's rulings holds a sentence of groups and a draft sentence (flat)."""
    rids = set()
    for h in flat:
        rids.update(st.where[h])
    return any(rids.intersection(st.where[g]) for g in groups)


def opens_section(st, g):
    """Whether group g's sentence opens the judge's section in half or more of the rulings that state it ("Federal
    Courts are Courts of limited jurisdiction." in Judge Zainey's Rule 12(b)(1) rulings that state it)."""
    w = st.where[g]
    return bool(w) and 2 * sum(1 for _bi, ui in w.values() if ui == 0) >= len(w)


def option_after(st, paras, groups, lead=None, general=True):
    """The draft paragraph an optional paragraph of groups goes after, -1 before the first: after the draft paragraph
    that holds the sentence its first sentence leans on (lead); else after the last draft paragraph whose first sentence
    comes before its first sentence in the judge's order (st.order()), -1 when none does (Kokkonen's "Federal courts are
    courts of limited jurisdiction" opens Judge Guidry's remand sections), past the paragraphs that refer back
    (place_after()); after the draft's last paragraph when no ruling of the judge's holds its first sentence and a draft
    sentence: an optional paragraph from another form of the section (Judge Guidry's federal officer paragraph), whose
    place in its own section says nothing of the draft's, or before the first when it states general rules (general:
    "Other rules the judge states", "Authorities the judge cites most") and its first sentence opens the judge's
    section (opens_section()). A paragraph on a subject (federal officer removal) opens only the sections on it."""
    if not paras:
        return -1
    flat = [g for p in paras for g in p]
    if lead is not None:
        return next(i for i, p in enumerate(paras) if lead in p)
    if not shares_ruling(st, groups[:1], flat):
        return -1 if general and opens_section(st, groups[0]) else len(paras) - 1
    r = st.order(flat + list(groups))
    x = r.index(groups[0])
    after = -1
    for i, p in enumerate(paras):
        if r.index(p[0]) < x:
            after = i
    return place_after(st, paras, after)


def order_options(st, paras, extras):
    """Optional paragraphs after one draft paragraph, in place: first one whose first sentence leans on the sentence
    before it (dangles() with its connective: "Otherwise, if matters outside the pleading are presented ..." leans on
    the draft paragraph's last sentence), then in the judge's order."""
    if not extras:
        return extras
    flat = [g for p in paras for g in p]
    r = st.order(flat + [e["groups"][0] for e in extras])
    extras.sort(key=lambda e: (e["after"], not dangles(opening(st, e["groups"][0], strip=False)), r.index(e["groups"][0])))
    return extras


# A sentence that points to words of the sentence before it: "this limited jurisdiction" after "Federal courts are
# courts of limited jurisdiction".
LEAD_REF_RE = re.compile(r"\b(?:this|that|these|those|such)\s+([a-z-]+(?:\s+[a-z-]+)?)")
LEAD_REF_CHARS = 220


def lead_sentence(st, e, flat, held):
    """The sentence an optional paragraph on a subject (extra e) takes before its first sentence though another
    optional paragraph holds it (held), else None: every ruling that states the first sentence holds it right before,
    in the same paragraph (two rulings at least), and the first sentence points to its words (LEAD_REF_RE: "While
    federal courts typically 'must presume that a suit lies outside this limited jurisdiction ...'" after Kokkonen's
    "Federal courts are courts of limited jurisdiction" in the three rulings of Judge Guidry that state it)."""
    f = e["groups"][0]
    hs = set()
    for rid, (bi, ui) in st.where[f].items():
        units = st.blocks[bi]["units"]
        if not ui or units[ui - 1]["para"] != units[ui]["para"]:
            return None
        hs.add(units[ui - 1]["g"])
    if len(hs) != 1 or len(st.where[f]) < 2:
        return None
    h = hs.pop()
    if h in flat or h in e["groups"] or h not in held or not offerable(st, h) or dangles(opening(st, h)):
        return None
    for m in LEAD_REF_RE.finditer(prop_text(st.unit(st.version[f])["segs"])[:LEAD_REF_CHARS]):
        words = content_words(m.group(1))
        if words and words <= st.words[h]:
            return h
    return None


def settle_options(st, paras, extras):
    """The optional paragraphs as the draft offers them: a sentence of "Authorities the judge cites most" on the
    subject of another optional paragraph joins that paragraph, in the judge's order (Howery's sentence on factual
    disputes under the federal officer removal statute opens Judge Guidry's federal officer paragraph), unless it would
    open the paragraph leaning on a sentence before it; "Authorities the judge cites most" goes where its first sentence
    stands in the judge's order (option_after()); then order_options()."""
    cited = next((e for e in extras if e["key"] == "cited"), None)
    if cited:
        subjects = subjects_for(st.topic)
        rxs = {}
        for k, _l, rx in subjects:
            rel = RELATED_SUBJECTS.get(k)
            rxs[k] = re.compile("|".join([rx.pattern] + [r.pattern for k2, _l2, r in subjects if k2 in rel]), rx.flags) if rel else rx
        keep = []
        for g in cited["groups"]:
            text = subject_text(st.unit(st.version[g])["segs"])
            key = next((k for k, _l, rx in subjects if rx.search(text)), None)
            host = next((e for e in extras if e is not cited and e["key"] == key), None) if key else None
            if host is None and key:
                # a related subject's sentence joins the paragraph of the subject it belongs to
                host = next((e for e in extras if e is not cited and e["key"] in rxs and key in RELATED_SUBJECTS.get(e["key"], ())), None)
            if host is not None:
                # in the judge's order where a ruling holds it beside the paragraph's sentences, else at its end
                gs = ([h for h in st.order(host["groups"] + [g]) if h in host["groups"] or h == g]
                      if shares_ruling(st, [g], host["groups"]) else host["groups"] + [g])
                if not (gs[0] == g and dangles(opening(st, g))):
                    host["groups"] = gs
                    host["n"] = max(host["n"], shown_n(st, g))
                    if gs[0] == g and host["key"] != "core":
                        host["after"] = option_after(st, paras, gs, general=False)
                    continue
            keep.append(g)
        if keep:
            # a sentence the same rulings hold right after one of them goes with it when it cites no other authority
            # ("While Rules 59 and 60 apply to final judgments only, ... Rule 54(b) controls. Id." after the Holmes
            # sentence in seven of Judge Fallon's rulings)
            flat = [g for p in paras for g in p]
            held = set(flat) | {g for e in extras for g in e["groups"]}
            covered = set()
            for g in flat:
                covered |= st.props[g]
            run = []
            for g in keep:
                run.append(g)
                bi, ui = st.version[g]
                units = st.blocks[bi]["units"]
                keys, last = set(st.unit(st.version[g])["keys"]), g
                for k in range(ui + 1, min(ui + 1 + CITED_RUN, len(units))):
                    u = units[k]
                    h = u["g"]
                    if (h in held or h in run or h in keep or not st.version[h] or st.sup[h] < 2 or not usable(u)
                            or u["para"] != units[ui]["para"] or not offerable(st, h) or not stands_before(st, last, h)
                            or not set(st.unit(st.version[h])["keys"]) <= keys or repeats_draft(st, h, flat, covered)):
                        break
                    run.append(h)
                    last = h
            keep = run
            cited["groups"] = keep
            cited["n"] = max(shown_n(st, g) for g in keep)
            cited["after"] = option_after(st, paras, keep)
        else:
            extras.remove(cited)
    # a paragraph on a subject takes the sentence its first sentence points to, though another optional paragraph
    # holds that sentence too, and stands where the rulings that state the two put them
    flat = [g for p in paras for g in p]
    subjects = {k for k, _l, _r in subjects_for(st.topic)}
    for e in extras:
        if e["key"] in subjects:
            h = lead_sentence(st, e, flat, {g for x in extras if x is not e for g in x["groups"]})
            if h is not None:
                e["groups"] = [h] + e["groups"]
                e["n"] = max(e["n"], shown_n(st, h))
                e["after"] = option_after(st, paras, e["groups"], general=False)
    return order_options(st, paras, extras)


RESTATE_SHARE = 0.8
CITED_RUN = 3       # settle_options(): the sentences that go on after a sentence of "Authorities the judge cites most"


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
    out = set(u.get("keys") or ())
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


# A rule the judge states in other words in each ruling is offered in a wording of one ruling only when the sentence
# cites its authority and does not point into a list (CORE_LIST_RE, read past a leading connective: "Finally, the
# fourth requirement is ...", "... adjust its
# typical § 1404(a) analysis in three ways.", a sentence ending in a colon).
CORE_LIST_RE = re.compile(r"^\W*(?:The\s+)?(?:first|second|third|fourth|fifth|sixth|last|final)\s+(?:requirement|element|factor|prong|step|"
                          r"inquiry|question|consideration|condition|part)s?\b|\b(?:in|by)\s+(?:two|three|four|five|six|several)\s+"
                          r"(?:ways|respects|steps)\b|:\s*$", re.I)


def core_single(st, g):
    """Whether group g's wording, the judge's sentence of one ruling, can stand for a rule in "Other rules the judge
    states": it cites an authority (cites_any()) and does not point into a list (CORE_LIST_RE)."""
    u = st.unit(st.version[g])
    return cites_any(u) and not CORE_LIST_RE.search(opening(st, g).strip())


def core_rules(st, used, paras, extras):
    """The optional paragraph "Other rules the judge states": for each rule of the checklist that the judge's sentences
    state in CORE_SHARE of the judge's recent rulings on the standard (two at least, the rulings counted whatever the
    wording) and that neither the draft nor another optional paragraph states, the judge's sentence stating it: its
    recurring wording (its wordings counted together, in the wording of the judge's recent rulings), else, when the
    judge states the rule in other words in each ruling, the wording of the version of the section the draft follows,
    else the newest ("A federal court may exercise personal jurisdiction over a nonresident defendant if (1) ...",
    which Judge St. John's newest ruling states as "Louisiana's long-arm statute reaches to the extent the Fourteenth
    Amendment allows"); one that leans on the sentence before it or repeats a draft sentence gives way to the next;
    the rules the judge states most first, CORE_MAX at most; in the judge's order, after the draft paragraph whose
    sentences come before them. None when the draft states every such rule."""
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
        for cls in (alt_classes(st, gs, contain=True) if gs else ()):
            n = len(set().union(*(st.groups[g]["reps"] for g in cls)))
            # a wording that cites its authority first, then the wording of the judge's recent rulings
            for g in sorted(cls, key=lambda x: (cites_any(st.unit(st.version[x])), st.rsup[x], st.last[x], st.sup[x], -x),
                            reverse=True):
                if dangles(opening(st, g)) or repeats_draft(st, g, flat + picked, covered):
                    continue
                # a sentence that holds a draft sentence's words ("All reasonable inferences are drawn in favor of
                # the nonmoving party, but ...") or most of its words with its authority (restates_cited()) is left
                # out; one that states a rule the draft states beside the new one gives way to one that states the
                # new rule alone
                if restates(st, g, flat) or restates_cited(st, g, flat):
                    continue
                if n < 2 and not core_single(st, g):
                    continue
                # a recurring wording first; of wordings of one ruling each, the draft's version's, then the newest
                k = (n >= 2, not (st.props[g] & covered), n, n < 2 and st.csup[g] > 0, st.last[g], -g)
                if bk is None or k > bk:
                    best, bk = g, k
                break
        if best is None:
            continue
        picked.append(best)
        support[best] = bk[2]
        covered |= st.props[best]
        if len(picked) >= CORE_MAX:
            break
    if not picked:
        return None
    r = st.order(flat + picked)
    picked.sort(key=r.index)
    x = r.index(picked[0])
    after = option_after(st, paras, picked)
    # where the judge states the first of them right after a draft sentence, in that sentence's paragraph, in half of
    # the rulings that state it (two at least), the option follows that sentence's paragraph ("The plausibility
    # standard is not akin to a probability requirement ..." closes Judge Vitter's first paragraph)
    prev = follows_draft(st, picked[0], flat)
    if prev is not None:
        after = next(i for i, p in enumerate(paras) if prev in p)
        if not closes_paragraph(st, picked[0]):  # the judge's own paragraph ends with it: it stands between the two
            after = place_after(st, paras, after)
    return {"key": "core", "label": "Other rules the judge states", "after": after,
            "n": max(shown_n(st, g) for g in picked), "groups": picked}


def closes_paragraph(st, g):
    """Whether group g's sentence is the last of its paragraph in half or more of the rulings that state it (two at
    least)."""
    n = 0
    for rid, (bi, ui) in st.where[g].items():
        units = st.blocks[bi]["units"]
        n += ui + 1 == len(units) or units[ui + 1]["para"] != units[ui]["para"]
    return n >= 2 and 2 * n >= len(st.where[g])


def follows_draft(st, g, flat):
    """The draft sentence (a group of flat) that the rulings stating group g's sentence hold right before it, in its
    paragraph: in half of them or more, two at least; else None."""
    count = collections.Counter()
    for rid, (bi, ui) in st.where[g].items():
        units = st.blocks[bi]["units"]
        if ui and units[ui - 1]["para"] == units[ui]["para"] and units[ui - 1]["g"] in flat:
            count[units[ui - 1]["g"]] += 1
    if not count:
        return None
    h, n = min(count.items(), key=lambda kv: (-kv[1], kv[0]))
    return h if n >= 2 and 2 * n >= len(st.where[g]) else None


# ------------------------------------------------------------------------------------------------ writing

QUOTE_SPACE_RE = re.compile(r"(?<=[.,;:!?])\s+(?=[’”])")
DASH_SPACE_RE = re.compile(r"(?<=[’”])\s+(?=—)|(?<=—)\s+(?=[‘“])")


SPLIT_RULE_FIX_RE = re.compile(r"((?:\bR\. (?:Civ|Evid|App|Crim)\. P\.|\bRules?|§) \d) (?=\d)")


def tidy(text):
    """Spaces the PDF put inside a quotation's close ("statements. ’”"), beside a dash between quotations, and inside
    a rule's number ("Fed. R. Civ. P. 5 4(b)")."""
    return rejoin_split(SPLIT_RULE_FIX_RE.sub(r"\1", DASH_SPACE_RE.sub("", QUOTE_SPACE_RE.sub("", text))))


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
        # a caption can leave the middle initial out ("MAGISTRATE JUDGE MICHAEL" / "NORTH")
        _JUDGE_WORDS.extend([w for w in n if not re.fullmatch(r"[A-Z]\.?", w)] for n in list(_JUDGE_WORDS)
                            if any(re.fullmatch(r"[A-Z]\.?", w) for w in n))
        _JUDGE_WORDS.append(["-"])
    return _JUDGE_WORDS


def judge_in(party):
    """Whether a caption party holds a magistrate judge's surname: the caption's right column read into the party."""
    ws = set(re.findall(r"[A-Z]+", (party or "").upper()))
    return any(n[-1] in ws for n in judge_words() if n != ["-"])


# A caption line that holds a business designation alone, after a line that ends with a comma.
CAPTION_DESIGNATION_RE = re.compile(r"(?i)(?:INC|INCORPORATED|LLC|L\.L\.C|CORP|LTD|L\.P|LP|LLP|L\.L\.P|N\.A|P\.C|PLC|PLLC|APLC|S\.A)\b\.?"
                                    r"(?:,?\s+ET\s+AL\.?)?\s*$")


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
    commas = set()                       # the parts a caption line ends after with a comma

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
        c = l.strip(" ,;*")
        if c and l.rstrip(" ;*").endswith(","):
            commas.add(c)
        return c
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
        t, prev = "", ""
        for x in parts:
            if prev in commas and CAPTION_DESIGNATION_RE.match(x):
                t = t + ", " + x          # "INLAND MARINE SERVICES," / "INC.": the comma the line before ends with
            else:
                t = t + x if t.endswith(("-", "/")) else (t + " " + x if t else x)
            prev = x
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


OWN_PARTICLES = {"de", "la", "le", "les", "du", "des", "del", "della", "di", "da", "van", "von", "der", "den", "pour", "au", "aux", "et", "y"}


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
        if raw and i and core.lower() in OWN_PARTICLES and core[:1].isupper() and not w.endswith(".") and i + 1 < len(words):
            # a particle the ruling writes in lower case inside the name ("Lycée Français International de la Louisiane")
            nxt = re.sub(r"[^\w].*$", "", words[i + 1])
            pair = collections.Counter(m.group(1) for m in re.finditer(r"(?<![\w])(" + re.escape(core) + r")\s+" + re.escape(nxt) + r"(?![\w])", raw, re.I)) if nxt else {}
            if pair.get(core.lower(), 0) > pair.get(core, 0):
                new = core.lower()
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


# Kinds of business entity by the words that designate them, for named(): "Inc." and "LLC" are two entities.
DESIGNATIONS = {"inc": "inc", "incorporated": "inc", "llc": "llc", "co": "co", "company": "co", "corp": "corp", "corporation": "corp",
                "ltd": "ltd", "limited": "ltd", "lp": "lp", "llp": "llp", "pc": "pc", "plc": "plc"}


def _us_words(ws):
    """Name words with 'united states' as 'u s'."""
    out, i = [], 0
    while i < len(ws):
        if ws[i] == "united" and ws[i + 1:i + 2] == ["states"]:
            out += ["u", "s"]
            i += 2
        else:
            out.append(ws[i])
            i += 1
    return out


def inner_party(second, caption_def):
    """The party a cut PACER title names, completed from inside the caption's defendant: its words, three or more, in
    a row after other words of the caption, the last perhaps cut. '' without them."""
    ws = re.findall(r"[A-Za-z0-9\u2019']+", second or "")
    if len(ws) < 3:
        return ""
    pat = r"[\s,.&]+".join(re.escape(w) for w in ws) + r"[A-Za-z\u2019']*"
    m = re.search(r"(?i)(?<![A-Za-z])" + pat, caption_def or "")
    if not m or not m.start():
        return ""
    return re.split(r"(?i)[,;]|\bET\s+AL\b", (caption_def or "")[m.start():])[0].strip()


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
    cd_all = cd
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
        # "United States Department " (cut) and the caption's "U.S. DEPARTMENT OF TRANSPORTATION": one spelling
        h2, d2 = _us_words(head), _us_words(dw)
        if (h2 != head or d2 != dw) and h2 and d2[:len(h2)] == h2:
            return first + " v. " + party_case(cd, title, second), True
        # the title's party inside the caption's, after an official's name and office: "United States Citizenship and
        # Immi" and "UR JADDOU, DIRECTOR OF UNITED STATES CITIZENSHIP AND IMMIGRATION SERVICES"
        inner = inner_party(second, cd_all)
        if inner:
            return first + " v. " + caption_case(inner, title), True
        # else, where the cut took part of a word, the caption may name another defendant, the party in the case now
        # ("Hammond et al v. U.S. Bureau of Alcohol, Tobacco, Firearms And Explosi" on the docket, "UNITED STATES OF
        # AMERICA" on the ruling); a title that ends on a whole word stays
        if sc._uncut(title) == title or judge_in(cd):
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
    if joined or not same_case or odd(cd):
        return title, False
    if any(w in dw for w in sw):
        # The title's defendant shares a word with the caption's. One party under two spellings keeps the PACER title.
        # Two entities take the caption's (round 5): the same words under another kind of entity ("Pere Antoine, Inc."
        # on the docket, "PERE ANTOINE, LLC" on the ruling, NJB r56), or two names that begin with the same word, each
        # holding a word the other lacks, the designations aside, and the two unlike ("BP America Production Company"
        # and "BP EXPLORATION & PRODUCTION, INC.", SSV daubert; a caption the PDF split, "ASSOCI ATED", stays a
        # spelling of the title's).
        if not ENTITY_RE.search(cd):
            return title, False
        ws = [_norm_words(x.replace(".", "")) for x in (second, cd)]
        (sb, sk), (db, dk) = (([w for w in x if w not in DESIGNATIONS], {DESIGNATIONS[w] for w in x if w in DESIGNATIONS}) for x in ws)
        if sb == db:
            other = bool(sk and dk and not sk & dk)
        else:
            # under the same leading name only: a first-listed defendant of another name, an official with a title, or
            # a caption the reader cut ("DOUGLAS COLLINS, SECRETARY, U.S. DEPARTMENT OF VETERAN") leaves the title
            other = bool(sb and db and sb[0] == db[0] and set(sb) - set(db) and set(db) - set(sb)
                         and difflib.SequenceMatcher(None, second.lower(), cd.lower()).ratio() < 0.75)
        return (first + " v. " + caption_case(cd, title), False) if other else (title, False)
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
    if "arbitration" in tags and not re.search(r"reconsider", head, re.I):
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


_DECREE_WORDS = {}     # (case, doc) -> {motion's docket number: the decree's words for it}, for topic_outcome()


# A kind an event's name can stand for beside its own: a motion for judgment as a matter of law under Rule 50(b) may carry
# a request for a new trial in the alternative, and CM/ECF files the two under the first.
EVENT_NEAR = ({"jmol", "newtrial"},)
EVENT_PART_RE = re.compile(r",\s*(?=Order\s+on\b)|\s+AND\s+(?=Order\s+on\b)", re.I)


def event_tags(event):
    """The kinds of the motions a ruling's event names, each "Order on Motion ..." part read by itself, or an empty set
    when a part is of an unknown kind (the event then does not tell what the ruling decided). motion_tags() reads one
    motion's name: of "Order on Motion for Summary Judgment, Order on Motion to Dismiss/Failure to State a Claim" it
    gave the first motion alone (Polizzi, round 5)."""
    out = set()
    for part in EVENT_PART_RE.split(event or ""):
        t = motion_tags(part)
        if not t:
            return set()
        out |= t
    return out


# A request under Rule 56(d) by its name: "Rule 56(d) Motion", "Motion to Deny or Defer Summary Judgment", "Motion to Defer
# Consideration of Plaintiff's Motion for Partial Summary Judgment", "Motion for Additional Discovery".
R56D_REQUEST_RE = re.compile(r"\b56\s*\(\s*[df]\s*\)|\bdefer\w*\b|\bcontinu\w+\b[^.]{0,60}\bsummary\s+judgment"
                             r"|\badditional\s+discovery\b", re.I)


def r56d_outcome(row, o):
    """The outcome of the request under Rule 56(d) that a ruling decides, for the Rule 56(d) standard. The party that
    asks under Rule 56(d) opposes the summary-judgment motion, so that motion's outcome is not the request's: Cotton v.
    Hammond Stolley (2:25-cv-00455 doc 20) granted summary judgment, which denied the request, and Robichaux v.
    Huntington Ingalls (2:22-cv-00610 doc 57) denied summary judgment without prejudice as premature, the relief the
    rule gives. Read on Dec. 26, 2026 against 13 rulings behind the Rule 56(d) drafts: the summary-judgment motion's
    outcome was the request's in none of the ten that granted summary judgment or denied it without prejudice.

    A motion named as the request gives its own outcome (Burgh Investments v. Ohio Security, 2:24-cv-02339 doc 31: the
    "Motion to Defer Consideration of Plaintiff's Motion for Partial Summary Judgment", granted). Else summary judgment
    granted in full reads "denied" and summary judgment denied without prejudice reads "granted"; any other outcome of
    a summary-judgment motion states none for the request, "", and so does a ruling whose motions are all named, of
    known kinds, and none of these two. None when a motion is not named (the ruling's outcome stands: a ruling on the
    request alone)."""
    import outcome_text as ot
    pairs = [(str(d), v) for d, v in (o.get("motions") or []) if d]
    if not pairs and o.get("outcome"):
        pairs = [(str(o.get("motion_doc") or ""), o["outcome"])]
    if not pairs:
        return None
    names = motion_names(row, [d for d, _v in pairs if d])
    parts = [x for x in EVENT_PART_RE.split(row.get("event") or "") if x.strip()]
    if len(pairs) == 1 and not names.get(pairs[0][0]) and len(parts) == 1:
        names[pairs[0][0]] = parts[0]                # the one motion the ruling's event names
    asked = [v for d, v in pairs if R56D_REQUEST_RE.search(names.get(d) or "")]
    if asked:
        return ot.combine(asked, len(asked) == 1)
    judged = [v for d, v in pairs if "r56" in motion_tags(names.get(d) or "")]
    if not judged:
        # motions of known kinds, none a summary-judgment motion or the request (Holmes v. Reddoch, 2:23-cv-01247 doc
        # 83, decided motions to vacate): no outcome for the request
        return "" if all(motion_tags(names.get(d) or "") for d, _v in pairs) else None
    if all(v == "granted" for v in judged):
        return "denied"
    if all(v == "denied_wop" for v in judged):
        return "granted"
    return ""


def topic_outcome(row, o, topic):
    """The outcome of the motions of `topic`'s kind that a ruling decides, by its outcome row `o`: None when the
    standard is read for no motion, or when no motion of the standard's kind is named and another motion is not named
    (the ruling's outcome stands); "" when every motion the ruling decides is named, of a known kind, and none of the
    standard's kind (Plaquemines Parish v. Helis Oil & Gas, 2:18-cv-05260 doc 62, decided motions to remand, and its
    section on a stay is not a stay granted).

    The motions of the standard's kind that the ruling names and decides give the outcome although its other motions
    are not named (round 5: Sullivan v. Crosby, 2:25-cv-00243 doc 76, granted the summary-judgment motion, doc 66, and
    mooted three motions the sources do not name; its row reads "moot", and the Rule 56 draft passed it over for the
    moving party). Where no source names a motion, the words of the ruling's decree for it tell its kind ("motion
    (Rec. Doc. 66) for summary judgment"). A row that reads one motion goes to one_motion_outcome(); where that motion's name is not on file,
    the ruling's own event names it: an event of known kinds, none the standard's or a near kind, states no outcome for
    the standard, "" (Sears v. Cvitanovich, 2:25-cv-01927 doc 45, an "Order on Motion for Reconsideration" that upheld
    a dismissal, was the Rule 12(b)(6) draft's denial for the opposing party)."""
    import outcome_text as ot
    if topic == "r56d":
        return r56d_outcome(row, o)                  # the request's outcome, which the summary-judgment motion's is not
    accept = TOPIC_ACCEPT.get(topic)
    pairs = [(str(d), v) for d, v in (o.get("motions") or []) if d]
    if not accept:
        return None
    if len(pairs) < 2:
        v = one_motion_outcome(row, o, topic, accept)
        d = str(o.get("motion_doc") or "")
        if v is None and o.get("outcome") and d and not motion_tags(motion_names(row, [d]).get(d) or ""):
            tags = event_tags(row.get("event") or "")
            if tags and not tags & accept and not any(tags & f and accept & f for f in NEAR_KINDS + EVENT_NEAR):
                return ""
        return v
    names = motion_names(row, [d for d, _v in pairs])

    def decree():
        # the words of the ruling's decree for each motion it cites by number, where motion_names() reads no name
        # from them ("Defendants' motion (Rec. Doc. 66) for summary judgment is GRANTED")
        key = (row["case"], str(row["doc"]))
        if key not in _DECREE_WORDS:
            p, out = text_path(row), {}
            if p.exists():
                for d, _v, w in ot.per_motion(p.read_text(encoding="utf-8", errors="replace"), row.get("event") or "", "order", key[1]):
                    out.setdefault(str(d), re.sub(r"\s+", " ", re.sub(r"\((?:R(?:ec)?\.\s?)?Docs?\.[^()]{0,24}\)?", " ", w)))
            _DECREE_WORDS[key] = out
        return _DECREE_WORDS[key]
    words = {} if all(names.get(d) for d, _v in pairs) else decree()
    tags = {d: motion_tags(names.get(d) or "") for d, _v in pairs}
    mine = [v for d, v in pairs if (tags[d] or motion_tags(words.get(d) or "")) & accept]
    if mine:
        return ot.combine(mine, len(mine) == 1)
    if not all(names.get(d) for d, _v in pairs):
        return None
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
# "Douglass ..., superseded by statute on other grounds, 28 U.S.C. § 636(b)(1)": history by a statute (rule 10.7.1(c))
HIST_STAT_RE = re.compile(r"^\s?,\s?(superseded\sby\sstatute(?:\son\sother\sgrounds)?)\s?,\s?$")


# Emphasis the plain text of a draft cannot carry (standards_cite._plain_tail()), inside a parenthetical that also
# states other changes: "(emphasis added; alterations omitted)" -> "(alterations omitted)"; the original's emphasis
# omitted: "(emphasis in original; citations omitted)" -> "(emphasis omitted; citations omitted)".
EMPH_PART_RE = re.compile(r"(?i)(?:emphas[ie]s|italics)\s(?:added|supplied)")
EMPH_ORIG_PART_RE = re.compile(r"(?i)(?:emphas[ie]s|italics)\sin\s(?:the\s)?(?:original|opinion)")


def drop_emphasis(tl):
    m = re.fullmatch(r"\((.*)\)", tl.strip())
    if not m or ";" not in m.group(1):
        return tl
    parts = [p.strip() for p in m.group(1).split(";")]
    keep = [("emphasis omitted" if EMPH_ORIG_PART_RE.fullmatch(p) else p) for p in parts if not EMPH_PART_RE.fullmatch(p)]
    if keep == parts:
        return tl
    return "(" + "; ".join(keep) + ")" if keep else ""


# Decisions of the Supreme Court issued per curiam that the corpus cites without the parenthetical in most rulings
# (rule 10.6.1(a)): key, a word of the name that must match.
PER_CURIAM = {"572 U.S. 650": "Tolan", "551 U.S. 89": "Erickson", "404 U.S. 519": "Haines", "577 U.S. 7": "Mullenix",
              "580 U.S. 73": "Pauly", "584 U.S. 100": "Kisela", "574 U.S. 10": "Shelby", "543 U.S. 194": "Brosseau",
              "592 U.S. 7": "Riojas"}


def per_curiam(key, tails):
    """A per curiam decision's tails with "(per curiam)" first, unless the judge's citation carries it."""
    word = PER_CURIAM.get(sc.canon_key(key))
    if not word or any(isinstance(t, str) and t.strip().lower() == "(per curiam)" for t in tails):
        return tails
    if word not in (sc.authority(key).get("n") or ""):
        return tails
    k = 0
    while k < len(tails) and isinstance(tails[k], str) and tails[k].strip().lower() in ("(en banc)", "(plurality opinion)"):
        k += 1
    return list(tails[:k]) + ["(per curiam)"] + list(tails[k:])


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
        m = HIST_STAT_RE.match(t) if isinstance(t, str) else None
        if m and isinstance(a, dict) and a.get("c") is not None and isinstance(b, dict) and "lit" in b and not b.get("sig"):
            h = {k: v for k, v in b.items() if k != "in"}
            a["tail"] = list(a.get("tail") or []) + [{"rel": m.group(1), "c": [h], "h": 1}]
            del out[i:i + 2]
            # the words had marked the case as cited inside a textual sentence: a citation sentence of its own
            before = out[i - 2] if i >= 2 and isinstance(out[i - 2], str) else ("" if i < 2 else None)
            after = out[i] if i < len(out) and isinstance(out[i], str) else None
            if (a.get("in") and not a.get("tx") and before is not None and (not before.strip() or SENTENCE_END_RE.search(before.rstrip()))
                    and after is not None and after.strip() in (".", ";")):
                a.pop("in", None)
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


def other_kind(row, o, topic):
    """"unclear" when a ruling's outcome is for a motion of another kind than `topic`'s: the outcome row names no
    motion, and the ruling's own event names motions of known kinds, none of the standard's or a near kind. Hotard v.
    PennyMac (2:25-cv-01634 doc 63), an "Order on Motion to Dismiss", granted the motion to dismiss and declined to
    reconsider an earlier order: its "granted" is not a grant of reconsideration. None otherwise (the outcome stands)."""
    accept = TOPIC_ACCEPT.get(topic)
    if not accept or not o.get("outcome") or o.get("motion_doc") or len([d for d, _v in o.get("motions") or [] if d]) >= 2:
        return None
    tags = motion_tags(row.get("event") or "")
    if not tags or tags & accept or any(tags & f and accept & f for f in NEAR_KINDS):
        return None
    return "unclear"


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
            rec = sc.authority(key, names=self.names.get(key), judge=self.code)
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
                if v is None:
                    v = other_kind(self.by_rid[rid], o, key)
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
        tails = per_curiam(s["c"], s.get("tail") or [])
        if tails:
            d["tail"] = self.tails(tails)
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
        """A citation's parentheticals for the file: the Bluebook's words for an omission the judge words otherwise
        (sc.norm_tail()), an apostrophe inside a quoted parenthetical as the sentences print it ("an expert's
        reliability", CJB daubert 4.2), and the order of rule 1.5(b) (sc.order_tails(): the cached reading holds the
        order of the code that read it)."""
        out = []
        for tl in tails:
            if isinstance(tl, str):
                tl = drop_emphasis(tl)
                if tl:
                    out.append(TAIL_APOS_RE.sub("\u2019", sc.norm_tail(tl)))
            elif "x" in tl:
                # text the tokenizer kept as written takes the reporters' spacing (sc.norm_reporters(): "F. Supp 2d")
                x = [sc.norm_reporters(i) if isinstance(i, str) else i for i in self.segs(tl["x"], unit=False)]
                if x and isinstance(x[0], str) and FIRST_REL_RE.match(x[0]):
                    # rule 10.6.2: "(first citing A; and then citing B)" (DJP r56 2.3 had "; then citing" for the last)
                    for k in range(len(x) - 1, -1, -1):
                        ms = list(THEN_REL_RE.finditer(x[k])) if isinstance(x[k], str) else []
                        if isinstance(x[k], str) and "; and then " in x[k]:
                            break
                        if ms:
                            x[k] = x[k][:ms[-1].start()] + "; and then " + x[k][ms[-1].end():]
                            break
                out.append({"x": x})
            elif "rel" in tl:
                d = {"rel": tl["rel"], "c": [self.seg(c) for c in tl.get("c") or []]}
                if tl.get("h"):
                    d["h"] = 1
                out.append(d)
        return sc.order_tails(out)


STATUTE_RE = re.compile(r"^(\d{1,2}) U\.S\.C\. §§? ?(\d+[a-z]?)")
FIRST_REL_RE = re.compile(r"first\s(?:citing|quoting)\b")
THEN_REL_RE = re.compile(r";\s?then\s(?=citing|quoting)")
TAIL_APOS_RE = re.compile(r"(?<=[A-Za-z])'(?=[a-z])")      # a straight apostrophe inside a word of a parenthetical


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
    for h in (a for a in adds if "hist" in a):
        # history for the unit's first citation of the authority (assemble())
        k = next((i for i, x in enumerate(segs) if isinstance(x, dict) and x.get("c") == h["hist"] and x.get("f") != "I"), None)
        if k is not None:
            segs[k] = dict(segs[k], tail=list(segs[k].get("tail") or []) + [h["tail"]])
    adds = [a for a in adds if "hist" not in a]
    if not adds:
        return segs
    tail = ""
    if segs and isinstance(segs[-1], str) and segs[-1].rstrip().endswith("."):
        tail = segs.pop()
        body = tail.rstrip()[:-1]
        if body:
            segs.append(body)
        tail = tail[len(body):]
    ends_cite = bool(segs) and isinstance(segs[-1], dict)
    sig = signal_at_end(segs) if ends_cite else ""
    def signed(a, cur):
        # (segment, signal in force after it): an authority the judge cites for the sentence with no signal joins the
        # citations that carry none; the others go under "see also"
        b = {k: v for k, v in a.items() if k != "plain"}
        if a.get("plain") and cur == "":
            return dict(b, sig="", add=1), ""
        return dict(b, sig="" if cur == "see also" else "See also", add=1), "see also"

    if ends_cite and sig not in LATE_SIGNALS:
        out, cur = segs, sig
        for a in adds:
            out.append("; ")
            seg, cur = signed(a, cur)
            out.append(seg)
    else:
        out, cur = segs + [(tail.rstrip() or ".") + " " if tail or ends_cite else " "], None
        for k, a in enumerate(adds):
            if k:
                out.append("; ")
            seg, cur = signed(a, "" if cur is None else cur)
            out.append(seg)
    out.append(".")
    return out


def pronoun_marks(st, g):
    """The pronouns of group g's printed sentence that the judge fits to the party: where copies of the sentence differ
    from the printed one only in pronouns (wording_class(), whatever they cite), the printed sentence's pronouns that
    another copy writes otherwise, in the sentence's order, each once: ["his", "him"] for "in support of his claim that
    would entitle him to relief" where another ruling reads "her claim ... entitle her". unit_json() carries them as
    the unit's "pn", for the page to mark as words to fit to the party."""
    v = st.version[g]
    if not v:
        return []
    u = st.unit(v)
    cls = wording_class(u)[0]
    mine = PRONOUN_WORD_RE.findall(letters_of(u))
    if not mine:
        return []
    vary = set()
    for m in st.groups[g]["members"]:
        o = st.unit(m)
        if m == v or wording_class(o)[0] != cls:
            continue
        theirs = PRONOUN_WORD_RE.findall(letters_of(o))
        if len(theirs) == len(mine):
            vary.update(i for i, (a, b) in enumerate(zip(mine, theirs)) if a != b)
    out = []
    for i in sorted(vary):
        if mine[i] not in out:
            out.append(mine[i])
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
    lc = dropped_connective(u["segs"]) if strip else ""
    if lc:
        d["lc"] = lc                 # the leading connective left out ("However"): the sentence before it in its ruling is not before it here
    pn = pronoun_marks(st, g)
    if pn:
        d["pn"] = pn                 # pronouns the judge fits to the party: other copies of the sentence write them otherwise
    cut = sum(1 for rid, _p in holders[:SRC_MAX] if rid in st.__dict__.get("cut_src", {}).get(g, ()))
    if cut or u.get("cut"):
        d["cut"] = max(1, cut)       # the listed rulings that add an aside about the case then before the court (cut_asides)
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
            d.pop("lc", None)        # the rule's text, with the judge's lead-in whole
            d.pop("pn", None)
    return d


CLOSE_QUOTE_RE = re.compile(r"[\u201d\u2019\"]\)?[.,;]?\s*$")


def rule_cite(st, g, segs):
    """A quotation of a rule or statute that the wording chosen leaves uncited takes the citation the judge's other
    copies of the sentence give it (Judge Milazzo's Rule 702 quotation: "Fed. R. Evid. 702." in JRK, none in
    Jacobson), the one most of those copies give."""
    if any(isinstance(x, dict) for x in segs) or not segs or not isinstance(segs[-1], str):
        return segs
    if not CLOSE_QUOTE_RE.search(segs[-1]) or not segs[-1].rstrip().endswith(("\u201d", "\u2019", '"')):
        return segs
    votes = collections.Counter()
    for m in st.groups[g]["members"]:
        cites = [x for x in st.unit(m)["segs"] if isinstance(x, dict)]
        if len(cites) == 1 and "lit" in cites[0] and not cites[0].get("sig") and not cites[0].get("in"):
            votes[cites[0]["lit"]] += 1
    if not votes:
        return segs
    lit = sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return list(segs[:-1]) + [segs[-1].rstrip() + " ", {"lit": lit, "sig": ""}, "."]


def fill_pins(st, g, segs):
    """A quotation cited without a page takes the page the judge's other copies of the sentence give it."""
    segs = rule_cite(st, g, segs)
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


# A word that closes the judge's list of rules ("Finally, ...") (strips(), an optional paragraph's first sentence).
CLOSING_WORD_RE = re.compile(r"\s*[\"“]?(?:Finally|Lastly|Last|In closing)\b", re.I)


def strips(st, order, prev=None):
    """For each group of the draft, in order: whether its leading connective goes (the sentence before it in its
    source is not the one before it in the draft; prev is the sentence before the first, for an optional paragraph
    the last sentence of the draft paragraph it follows). An ordinal stays when the draft's next ordinal sentence is
    the next ordinal ("First, ..." and later "Second, ..."); a later ordinal goes when the draft does not state the
    one before it, and "First," goes when its source's "Second," sentence is not in the draft."""
    out = []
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

    cut_asides(per, by_rid)
    general_roles(per)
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
            # ("one": 1), or the judge's newest rulings no longer use the section the earlier ones repeat ("one": 2, with
            # "old", the date that section was last stated: st.stale)
            old = bool(st.stale and st.template is None)
            one = sum(1 for g in flat if recurs(st, g)) < MIN_RECUR or old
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
            # An authority counts as cited in the draft only when a printed sentence cites it: where id_consensus()
            # gives an "Id." the authority most of the judge's copies give it, the printed copy's own antecedent is not
            # cited (ILRL r12b1: N. Clark's "Id." is Magee, the judge's other copies' is Ramming, and the draft prints
            # Ramming; the table had marked Magee as in the draft).
            printed = cited_numbers([u for p in P for u in p["u"]])
            in_draft = {k for k in in_draft if W.auth_ix.get(k) in printed}
            X, follows = [], set()
            for e in extras:
                ev = e.get("view") or st          # alt_paragraph(): the other version's wordings
                # the first optional paragraph after a draft paragraph keeps its connective when the paragraph's last
                # sentence is the one before it in its source ("Moreover, the nonmoving party may not rest upon mere
                # allegations ..." and then "However, 'where the movant bears the burden of proof at trial ...'")
                a = e["after"]
                prev = paras[a][-1] if ev is st and 0 <= a < len(paras) and a not in follows else None
                follows.add(a)
                # "Finally," stays only on the draft's last paragraph
                if prev is not None and CLOSING_WORD_RE.match(opening(st, e["groups"][0], strip=False)) and (
                        a < len(paras) - 1 or sum(1 for x in extras if x["after"] == a) > 1):
                    prev = None
                ecut = strips(ev, e["groups"], prev)
                # a subject's paragraph keeps the judge's paragraph breaks: a unit with "p" starts a paragraph of it
                brk = option_breaks(st, e["groups"]) if ev is st and e["key"] not in ("core", "cited") else set()
                us = close_quotes([unit_json(W, ev, g, strip=c) for g, c in zip(e["groups"], ecut)])
                for g, uj in zip(e["groups"], us):
                    if g in brk:
                        uj["p"] = 1
                X.append({"key": e["key"], "label": e["label"], "after": e["after"], "n": e["n"], "u": us})
            N = st.N
            A = auth_rows(W, auth_n, in_draft, getattr(st, "twins", {}), N,
                          lambda akey: round(court_auth[key][akey] / court_n[key], 3) if court_n[key] else 0)
            dates = sorted({by_rid[r]["date"] for r in rids})
            topics[key] = {"n": N, "since": dates[0], "latest": dates[-1], "paras": P, "extra": X, "auth": A,
                           "recent": [W.r(r) for r in st.reps[:RECENT_MAX]], "court": court_n[key]}
            if one:
                topics[key]["one"] = 2 if old else 1
                if old:
                    topics[key]["old"] = max(by_rid[r]["date"] for r in st.stale)
            index["judges"].setdefault(code, {})[key] = [N, dates[-1]] + ([1] if one else [])
        own_later(topics, W.rulings)
        W.topic_outcomes(topics)
        doc = {"v": VERSION, "judge": code, "name": names[code], "built": built, "auth": W.auth, "rulings": W.rulings, "topics": topics}
        changed = write_json(out_dir / f"{code}.json", doc)
        log(f"{code}: {len(topics)} standards{'' if changed else ', unchanged'} ({time.time() - t0:.0f} s)")
    if not (judge or topic_only):
        write_json(out_dir / "index.json", index)
    return index


def cited_numbers(units):
    """The numbers (Writer.a()) of the authorities the units' printed segments cite, parentheticals and subsequent
    history included."""
    out = set()

    def walk(x):
        if isinstance(x, dict):
            c = x.get("c")
            if isinstance(c, int) and not isinstance(c, bool):
                out.add(c)
            for v in x.values():
                if isinstance(v, (list, dict)):
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for u in units:
        walk(u.get("s"))
    return out


def auth_rows(W, auth_n, in_draft, twins, rulings, share):
    """The rows of a standard's authority table, [authority, rulings, court share, in draft], most cited first, at most
    AUTH_LIST. One decision the judge cites by Westlaw number in some rulings and by reporter in others is one row
    under the reporter (`twins`: Westlaw key -> reporter key; round 5, JTM recon listed Austin v. Kroger Texas twice,
    6 and 3 rulings). A citation without a name on file that the draft does not cite stays out of the table (a short
    form read as an authority of its own: "Bell Atl. Corp., 550 U.S. 547", JTM r12b6; "Dyer, No. 12-CV-1785, 2013 WL
    609307", DJP r12b6; "cert denied, 502 U.S. 1049", DJP remand)."""
    n = dict(auth_n)
    for wl_key, twin in sorted((twins or {}).items()):
        if wl_key in n and wl_key != twin:
            n[twin] = min(n.get(twin, 0) + n.pop(wl_key), rulings or 10 ** 9)
    rows = []
    # (among authorities the judge cites in as many rulings: those the draft cites, then the larger share of the court's
    # rulings; before, the 30-row limit could cut an authority the draft cites and list one it does not)
    for akey, c in sorted(n.items(), key=lambda kv: (-kv[1], kv[0] not in in_draft, -share(kv[0]), kv[0])):
        if len(rows) >= AUTH_LIST:
            break
        if akey not in in_draft and not sc.authority(akey, names=W.names.get(akey), judge=W.code).get("n"):
            continue
        rows.append([W.a(akey), c, share(akey), 1 if akey in in_draft else 0])
    return rows


def own_later(topics, rulings):
    """The judge's own ruling is cited after the first sentence of a paragraph (unit_json(own=True)). Where that
    sentence's sources hold no ruling of the last sc.RECENT_YEARS years and a later sentence of the paragraph has one,
    the cite moves to the first such sentence: round 5, SSV recon 2.1 cited a 2022 ruling for the paragraph's first
    sentence, which no later ruling states in those words, though the judge's ruling of Aug. 6, 2026 holds the next
    sentence at page 5. `rulings`: the file's rulings, whose newest date sets the three years (sc.recent_from())."""
    cut = sc.recent_from(rulings)
    if not cut:
        return 0
    recent = lambda u: any((rulings[ri].get("date") or "") >= cut for ri, _page in u.get("src") or [])
    moved = 0
    for T in topics.values():
        for p in T.get("paras") or []:
            us = p.get("u") or []
            k = next((i for i, u in enumerate(us) if u.get("own")), None)
            if k is None or recent(us[k]):
                continue
            j = next((i for i in range(k + 1, len(us)) if not us[i].get("cur") and recent(us[i])), None)
            if j is not None:
                del us[k]["own"]
                us[j]["own"] = 1
                moved += 1
    return moved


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
    return f"[{u['n']}{'; Rule 702 before Dec. 1, 2023' if u.get('stale') else ''}{'; aside on the case left out' if u.get('cut') else ''}] "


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
        layout = []                     # (label, n, units); label None: a later paragraph of an optional paragraph

        def option(e):
            # an optional paragraph in the judge's paragraphs: a unit with "p" starts the next one
            first = True
            for u in e["u"]:
                if first or u.get("p"):
                    layout.append((e["label"] if first else None, e["n"], []))
                    first = False
                layout[-1][2].append(u)
        for e in after.get(-1, []):
            option(e)
        for i, p in enumerate(T["paras"]):
            layout.append(("", 0, p["u"]))
            for e in after.get(i, []):
                option(e)
        flat = [u for _l, _n, us in layout for u in us]
        picks, used, last = {}, set(), None
        for i, u in enumerate(flat):
            if u.get("own") and u.get("src"):
                pick = sc.choose_own(u["src"], rul, "move", used, key, last)
                if pick:
                    used.add(pick[0])
                    picks[i] = pick
                    last = pick[0]

        def own(ui):
            if ui not in picks:
                return None
            ri, page = picks[ui]
            return sc.own_entry(rul[ri], page, judge=d["judge"])
        runs = sc.render([[u["s"] for u in us] for _l, _n, us in layout], auth, own=own)
        print(f"==== {d['name']} {key}: {T['n']} rulings, {T['since']} to {T['latest']}"
              + ("  [one ruling's section: the judge's newest rulings do not use the section the earlier rulings repeat]"
                 if T.get("one") == 2 else
                 "  [one ruling's section: the judge's sections on the standard do not repeat]" if T.get("one") else ""))
        for (label, n, us), p in zip(layout, runs):
            lead = f"   + {label} ({n}): " if label else "     + " if label is None else "   "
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
