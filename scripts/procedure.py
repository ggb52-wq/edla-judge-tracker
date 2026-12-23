"""How each district judge handles procedure: data/procedure.json.

Two kinds of record, kept apart because they answer different questions and cover different periods.

1. Written rulings (since Jan. 1, 2022; data/opinions.json and opinions_text/). Each written ruling on a motion that a
   district judge signed is read once for what its own words state:

   * oral argument (`oa`): the Court heard argument on the motion ("held"); it cancelled an argument it had set
     ("cancelled"); it denied a request for argument or found argument unnecessary ("declined"); it dismissed a request as
     moot ("moot"); it decided the motion on the briefs without argument, with no request stated ("briefs"); it set
     argument ("set"); a party requested argument and the ruling does not say what became of the request ("requested").
     A sentence that cites a case, or speaks of an appeal, another court, or a magistrate judge's hearing, is not read.
     The silence of a ruling is not counted as a denial: most judges' rulings do not mention argument at all.
   * Rule 12 rulings granted in full or in part (`r12`): the dismissal's prejudice as the decree states it ("with",
     "without", "both", or "" when the decree does not say) and leave to amend ("granted", "denied", or ""), read from
     the conclusion and the decretal sentences only.
   * opposition (`unopposed`): the ruling states that the motion is unopposed or that no opposition was filed.
   * cross-motions (`cross`): the ruling decides cross-motions for summary judgment.
   * Rule 56(d) (`r56d`): the sentence in which the ruling takes up a party's request under Rule 56(d). What the Court
     did with the request is not read (see rule56d()).
   * experts (`expert`): on a motion to exclude or limit expert testimony, the fields of the experts named in the
     ruling's opening (`fields`) and whether the ruling states that a Daubert hearing was held (`hearing`).

   Each finding keeps the sentence it rests on (`q`, up to QUOTE_CHARS characters), so the site can show the words.

2. Docket events (since Oct. 18, 2026, the first day the court's RSS feed was kept; Sept. 17, 2026 for orders): every
   request for oral argument filed, every order setting a hearing on a motion, every oral argument the court's
   calendar listed, every minute entry of a motion hearing held, and every entry terminating hearings, by case. The
   feed names the entry and does not carry its text, so an event is tied to its case and not to a motion. These are
   kept here because data/feed.json keeps 14 days.

Incremental: a ruling is read again only when READER changes or its text changes (`opinions_text/index.json` chars).
No network call. Case names and opinion text come from whoever files: they are read as data and kept as plain text.

Run: python scripts/procedure.py [--rebuild] [--feed FILE ...]   (FILE: saved copies of data/feed.json to backfill from)
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
READER = 1          # raise when a reading below changes: every ruling is read again on the next pass
QUOTE_CHARS = 320
FEED_SINCE = "2026-10-18"

# ------------------------------------------------------------ text helpers
_STAMP = re.compile(r"(?:Case\s+\d:\d{2}-[a-z]{2}-\d+\S*\s+)?Document\s*\d{1,5}(?:-\d+)?\s*Filed\s*\d{1,2}/\d{1,2}/\d{2,4}"
                    r"(?:\s*Page\s*\d+\s*of\s*\d+)?", re.I)
_SENT = re.compile(r"(?<=[a-z0-9)\]”\"'’.])[.!?](?=\s+(?:[A-Z(“\"]|IT\b))")
# A sentence that cites authority or speaks of another proceeding is not the ruling's account of its own motion.
_CITE = re.compile(r"\b(?:Cir\.|F\.\s?(?:2d|3d|4th)|F\.\s?Supp|F\.\s?App|U\.S\.\s\d|S\.\s?Ct\.|So\.\s?[23]d|WL\s\d|"
                   r"appeal\w*|appellate|Fifth\s+Circuit|Court\s+of\s+Appeals?|en\s+banc|Supreme\s+Court|state\s+court|"
                   r"bankruptcy\s+court|magistrate\s+judge\s+(?:held|heard|conducted)|arbitrat\w+\s+(?:held|heard))", re.I)


def clean(text: str) -> str:
    t = _STAMP.sub(" ", text or "")
    return re.sub(r"\s+", " ", t).strip()


_ABBREV = re.compile(r"(?:\b(?:Rec|Doc|Docs|No|Nos|R|Id|Fed|Civ|Evid|Proc|P|v|vs|Inc|Co|Corp|Ltd|Mr|Ms|Mrs|Dr|Jr|Sr|St|"
                     r"Stat|Ann|art|arts|Art|La|Cir|Ct|Supp|App|e\.g|i\.e|cf|U\.S|L\.L\.C|L\.L\.P|seq|al|Sec|sec|Ex|Exs|"
                     r"Dkt|ECF|para|pp|p|ch|cl|Jan|Feb|Mar|Apr|Aug|Sept|Oct|Nov|Dec)|\b[A-Z])\.$")


def sentences(text: str) -> list[str]:
    """Sentences, not split after a citation abbreviation ("Rec. Doc. 45", "R. Doc.", "Fed. R. Civ. P.") or an initial."""
    out, start, buf = [], 0, ""
    for m in _SENT.finditer(text):
        piece = text[start:m.end()]
        start = m.end()
        buf += piece
        if _ABBREV.search(buf.rstrip()):
            continue
        out.append(buf.strip())
        buf = ""
    buf += text[start:]
    if buf.strip():
        out.append(buf.strip())
    return [s for s in out if s]


def quote(s: str, rx: re.Pattern | None = None, size: int = 0) -> str:
    """The sentence, cut to QUOTE_CHARS around the words a reading rests on (rx) when it is longer."""
    s = s.strip()
    QUOTE_CHARS = size or globals()["QUOTE_CHARS"]
    if len(s) <= QUOTE_CHARS:
        return s
    m = rx.search(s) if rx else None
    start = max(0, m.start() - 100) if m else 0
    if start:
        sp = s.find(" ", start)
        start = sp + 1 if 0 <= sp < start + 20 else start
    body = s[start:start + QUOTE_CHARS - 2].rstrip()
    return ("…" if start else "") + body + ("…" if start + QUOTE_CHARS - 2 < len(s) else "")


def conclusion(text: str) -> str:
    """The ruling's conclusion and decretal sentences: the text after the last CONCLUSION heading in the second half,
    else the sentences that order something in the last 40% of the text."""
    i = text.rfind("CONCLUSION")
    if i > len(text) * 0.5:
        return text[i:]
    tail = text[int(len(text) * 0.6):]
    return " ".join(s for s in sentences(tail) if re.search(r"\bORDER(?:ED|S)\b|\bGRANT|\bDEN(?:Y|IE)|\bDISMISS", s))


# ------------------------------------------------------------ oral argument
_OA = re.compile(r"\boral\s+arguments?\b|\bheard\s+(?:the\s+)?argument|\barguments?\s+(?:of\s+counsel|(?:was|were)\s+heard)|"
                 r"\bon\s+the\s+briefs\b", re.I)
_OA_NEG = re.compile(r"\b(?:without|no|not|unnecessary|decline\w*|den(?:y|ied|ies|ying)|cancel\w*|vacat\w*|moot|"
                     r"request\w*|waive\w*|would\s+(?:not\s+)?(?:be\s+)?(?:help|assist|aid))", re.I)
_OA_HELD = re.compile(r"\b(?:court|undersigned|judge)\s+(?:then\s+)?(?:held|heard|conducted|entertained|received)\s+"
                      r"(?:(?:the\s+)?parties'?\s+|counsel'?s?\s+)?(?:oral\s+)?arguments?\b|"
                      r"\boral\s+arguments?\s+(?:on\s+.{0,120}?)?(?:was|were)\s+(?:held|heard|conducted|presented)\b|"
                      r"\b(?:after|following|having)\s+(?:hearing|heard|considered|considering|reviewed)\s+.{0,160}?\boral\s+arguments?\b|"
                      r"\bconsidering\s+.{0,160}?\boral\s+arguments?\b|\bat\s+(?:the\s+)?oral\s+argument\b|"
                      r"\bduring\s+(?:the\s+)?oral\s+argument\b|\b(?:heard|hearing)\s+(?:the\s+)?arguments?\s+of\s+counsel\b|"
                      r"\b(?:parties|counsel)\s+(?:presented|made|gave)\s+oral\s+arguments?\b|\boral\s+argument\s+(?:held\s+)?on\s+"
                      r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d", re.I)
_OA_CANCEL = re.compile(r"\boral\s+argument.{0,160}?\b(?:cancel+ed|vacated|is\s+cancel)|\bcancel\w*\s+(?:the\s+)?"
                        r"(?:previously\s+(?:set|scheduled)\s+)?oral\s+argument", re.I)
_OA_DECLINE = re.compile(r"\brequests?\s+for\s+oral\s+arguments?\b.{0,200}?\b(?:is|are|was|were|be)\s+(?:hereby\s+)?DENIED\b|"
                         r"\brequests?\s+for\s+oral\s+arguments?\b.{0,60}?\bdenied\b|"
                         r"\bden(?:y|ies|ied|ying)\s+.{0,120}?\brequests?\s+for\s+oral\s+argument|"
                         r"\bden(?:y|ies|ied|ying)\s+oral\s+argument|"
                         r"\boral\s+argument\s+(?:is|was|would\s+be|to\s+be)\s+(?:un|not\s+)necessary|"
                         r"\bfinds?\s+(?:that\s+)?oral\s+argument\s+(?:is\s+)?(?:un|not\s+)necessary|"
                         r"\bdeclines?\s+to\s+(?:hold|hear|grant|entertain)\s+oral\s+argument|"
                         r"\boral\s+argument\s+(?:is|was)\s+(?:not\s+warranted|denied)|"
                         r"\bnot\s+persuaded\s+that\s+(?:oral\s+argument|it)\s+(?:would|is)|oral\s+argument\s+would\s+not\s+(?:be\s+)?(?:help|assist|aid)", re.I)
_OA_MOOT = re.compile(r"\brequests?\s+for\s+oral\s+arguments?\b.{0,200}?\b(?:DISMISSED|DENIED)\s+as\s+moot|"
                      r"\brequests?\s+for\s+oral\s+arguments?\b.{0,80}?\bmoot\b", re.I)
_OA_NONE_ASKED = re.compile(r"\b(?:no\s+party|neither\s+party|the\s+parties|no\s+one)\s+(?:has\s+|have\s+)?(?:did\s+not\s+|has\s+not\s+|have\s+not\s+)?"
                            r"request(?:ed)?\s+oral\s+argument|\b(?:did|do|has|have)\s+not\s+request\w*\s+oral\s+argument", re.I)
_OA_BRIEFS = re.compile(r"\bon\s+the\s+briefs\b|\bwithout\s+oral\s+argument\b|\bsubmitted\s+(?:for\s+decision\s+)?without\s+"
                        r"(?:oral\s+)?argument", re.I)
_OA_SET = re.compile(r"\boral\s+argument\s+(?:is|was|has\s+been)\s+(?:hereby\s+)?(?:set|scheduled|reset)\b|"
                     r"\b(?:set|schedule[sd]?)\s+(?:the\s+motion\s+for\s+)?oral\s+argument\b|\bshall\s+hear\s+oral\s+argument", re.I)
_OA_REQ = re.compile(r"\brequest(?:ed|s)?\s+(?:for\s+)?oral\s+argument|\boral\s+argument\s+(?:was|is|has\s+been)\s+requested", re.I)
OA_ORDER = ("held", "cancelled", "declined", "moot", "briefs", "set", "requested")


def oral_argument(text: str) -> tuple[str, str]:
    """The ruling's account of argument on its motion: (class, sentence), or ("", "") when the ruling is silent."""
    found: dict[str, str] = {}
    for s in sentences(text):
        if not _OA.search(s) or len(s) > 900 or _CITE.search(s):
            continue
        if re.search(r"\b(?:billed|hours?|invoice|time\s+entr\w*|spent)\b", s, re.I):
            continue  # a fee ruling's account of time billed for an argument
        if _OA_CANCEL.search(s):
            k = "cancelled"
        elif _OA_NONE_ASKED.search(s):
            k = "briefs"
        elif _OA_MOOT.search(s):
            k = "moot"
        elif _OA_DECLINE.search(s):
            k = "declined"
        elif _OA_HELD.search(s) and not re.search(r"\b(?:without|no|not)\s+(?:oral\s+)?argument|\bcancel|\bvacat|magistrate", s, re.I):
            k = "held"
        elif _OA_BRIEFS.search(s):
            k = "briefs"
        elif _OA_SET.search(s):
            k = "set"
        elif _OA_REQ.search(s):
            k = "requested"
        else:
            continue
        found.setdefault(k, s)
    for k in OA_ORDER:
        if k in found:
            return k, quote(found[k], _OA)
    return "", ""


# ------------------------------------------------------------ Rule 12: prejudice and leave to amend
_WITH_PREJ = re.compile(r"(?<!without\s)\bwith\s+prejudice\b", re.I)
_WOP = re.compile(r"\bwithout\s+prejudice\b", re.I)
_LEAVE_YES = re.compile(r"\bwith\s+leave\s+to\s+amend\b|\bleave\s+to\s+(?:amend|replead|file\s+an\s+amended)[^.]{0,60}?\b(?:is|are|be)\s+"
                        r"(?:hereby\s+)?GRANTED\b|\b(?:grants?|granted|given|afforded)\s+(?:\w+\s+){0,4}(?:leave|an?\s+opportunity)\s+to\s+"
                        r"(?:amend|replead|file\s+an\s+amended|cure)|\b(?:may|shall|must|is\s+(?:permitted|allowed|ordered)\s+to)\s+"
                        r"(?:file|submit|seek\s+leave\s+to\s+file)\s+(?:an?\s+)?(?:second\s+|third\s+)?amended\s+(?:complaint|petition|"
                        r"pleading|counterclaim|third[- ]party\s+complaint)|\b(?:may|shall)\s+amend\s+(?:his|her|its|their|the)\s+"
                        r"(?:complaint|petition|pleading)|\b(?:\w+[- ])?(?:\d+|seven|fourteen|twenty[- ]one|thirty|ten)\s+days\s+"
                        r"(?:from\s+(?:the\s+)?(?:entry|date)\s+of\s+this\s+order\s+)?(?:with)?in\s+which\s+to\s+amend|"
                        r"\b(?:\d+|seven|fourteen|twenty[- ]one|thirty|ten)\s+days\s+to\s+(?:amend|file\s+an\s+amended)", re.I)
_LEAVE_NO = re.compile(r"\bwithout\s+leave\s+to\s+amend\b|\bleave\s+to\s+amend\s+(?:is|be|was)\s+(?:hereby\s+)?DENIED\b|"
                       r"\bden(?:y|ies|ied)\s+(?:\w+\s+){0,6}leave\s+to\s+amend|\bamendment\s+would\s+be\s+futile\b|"
                       r"\bfutil(?:e|ity)\b[^.]{0,80}\bamend|\bnot\s+be\s+(?:given|granted|afforded)\s+leave", re.I)


def rule12(text: str) -> dict:
    dec = conclusion(text)
    wp, wop = bool(_WITH_PREJ.search(dec)), bool(_WOP.search(dec))
    yes = next((s for s in sentences(dec) if _LEAVE_YES.search(s) and not _CITE.search(s) and not re.search(r"\bshould\s+freely|justice\s+so\s+requires|"
                                                                                    r"Rule\s+15\(a\)\s+provides|\b(?:previously|earlier|nevertheless)\s+granted|\bhad\s+granted", s, re.I)), "")
    no = next((s for s in sentences(dec) if _LEAVE_NO.search(s) and not _CITE.search(s)), "")
    pj = "both" if wp and wop else "with" if wp else "without" if wop else ""
    leave = "granted" if yes else "denied" if no else ""
    pq = next((s for s in sentences(dec) if re.search(r"\bprejudice\b", s, re.I)), "")
    return {"pj": pj, "leave": leave, "q": quote(yes or no or pq or "", _LEAVE_YES if yes else _LEAVE_NO if no else re.compile("prejudice", re.I))}


# ------------------------------------------------------------ opposition, cross-motions, Rule 56(d)
_UNOPPOSED = re.compile(r"\b(?:the\s+)?motions?\s+(?:is|are|was|were|stands?)\s+(?:therefore\s+|thus\s+|also\s+|now\s+)?"
                        r"(?:deemed\s+)?unopposed\b|\bunopposed\s+motion|\bno\s+(?:memorandum\s+in\s+)?(?:opposition|response)"
                        r"\s+(?:to\s+the\s+motion\s+)?(?:has\s+been|was|were|is)\s+(?:timely\s+)?filed|\b(?:did|has|have|had)\s+not\s+"
                        r"(?:timely\s+)?(?:file[ds]?|submit(?:ted)?|filed)\s+(?:an?\s+|any\s+)?(?:opposition|response|memorandum\s+in\s+"
                        r"opposition)|\bfailed\s+to\s+(?:timely\s+)?(?:file|submit)\s+(?:an?\s+|any\s+)?(?:opposition|response|"
                        r"memorandum\s+in\s+opposition)|\bno\s+party\s+(?:has\s+)?(?:filed\s+an\s+)?oppos\w+|"
                        r"\bdoes\s+not\s+oppose\s+the\s+motion\b|\bdeemed\s+unopposed\b", re.I)
_NOT_UNOPPOSED = re.compile(r"\bunopposed\s+motions?\s+(?:for|to)\s+(?:an?\s+)?(?:expedit|extension|leave|continu|withdraw|substitut|enroll|seal)|"
                            r"\b(?:asserts?|argues?|arguing|contends?|alleg\w+|unless|if|whether|in\s+[A-Z][\w.]+,\s+the|charged|"
                            r"underlying\s+litigation|failed\s+to\s+(?:timely\s+)?(?:file|submit)\s+\w+\s+(?:response|opposition)\s+to\s+\w+['’]s)\b|"
                            r"\b(?:partially|partly)\s+unopposed|unopposed\s+(?:in\s+part|as\s+to)|"
                            r"\bwould\s+be\s+unopposed|\bopposition\s+to\s+the\s+(?:unopposed|motion\s+is\s+unopposed)", re.I)


def unopposed(text: str) -> str:
    head = text[: max(9000, len(text) // 3)]
    for s in sentences(head):
        if _UNOPPOSED.search(s) and not _NOT_UNOPPOSED.search(s) and not _CITE.search(s):
            return quote(s, _UNOPPOSED)
    return ""


_CROSS = re.compile(r"\bcross[- ]motions?\s+for\s+(?:partial\s+)?summary\s+judgment\b", re.I)


def cross_motions(text: str, event: str) -> str:
    if re.search(r"\bcross\b", event or "", re.I):
        return event[:QUOTE_CHARS]
    for s in sentences(text[:12000]):
        if _CROSS.search(s) and not _CITE.search(s):
            return quote(s, _CROSS)
    return ""


_R56D = re.compile(r"\b(?:Rule\s+)?56\s?\(\s?d\s?\)", re.I)
_R56D_RULE = re.compile(r"\bIf\s+a\s+nonmovant\s+shows|\bprovides\b|\bpermits\b|\bmay\s*:|\ballows\s+a\s+(?:court|party)|\bthe\s+party\s+seeking|"
                        r"\bmust\s+(?:show|set\s+forth|demonstrate)|\bis\s+designed|\bauthorizes\b|\bgenerally\b|\bbroadly\s+favored", re.I)


def rule56d(text: str) -> str:
    """The sentence in which a ruling takes up a party's request under Rule 56(d), or "". Whether the request was granted
    is not read: a Rule 56(d) motion asks the Court to "deny or defer" the motion for summary judgment, so the verbs of
    the request and of the ruling are the same words (checked Dec. 23, 2026: 5 of 17 automatic readings were right)."""
    for s in sentences(text):
        if _R56D.search(s) and not _CITE.search(s) and not _R56D_RULE.search(s) \
                and re.search(r"\b(?:motion|request|asks?|seeks?|moves?|argues?|contends?|urges?|invokes?|affidavit|declaration)\b", s, re.I) \
                and not re.search(r"\bmay\s+be\s+denied|\bUnder\s+Rule\s+56\s?\(d\),\s+the\s+Court\s+may", s, re.I):
            return quote(s, _R56D)
    return ""


# ------------------------------------------------------------ experts
FIELDS = [
    ("medical causation", r"medical\s+causation|specific\s+causation|general\s+causation"),
    ("physician", r"\bphysician|\bdoctor|\bM\.D\.|orthop(?:a)?edic|neurolog|neurosurg|radiolog|cardiolog|oncolog|surgeon|"
                  r"treating\s+(?:physician|doctor)|pain\s+management|psychiatr"),
    ("psychology", r"psycholog|neuropsycholog"),
    ("toxicology and exposure", r"toxicolog|epidemiolog|industrial\s+hygien|exposure\s+(?:assessment|expert)|dose"),
    ("engineering", r"engineer"),
    ("accident reconstruction", r"accident\s+reconstruct|biomechanic"),
    ("economics and damages", r"economist|economic\s+(?:expert|loss|damages)|lost\s+(?:wages|earnings|profits)|forensic\s+account|"
                              r"\baccountant|\bCPA\b|damages\s+expert"),
    ("life care and vocational", r"life\s+care\s+plan|vocational\s+(?:rehabilitation|expert|counselor)"),
    ("marine and vessel", r"marine\s+(?:surveyor|expert|safety)|naval\s+architect|maritime\s+(?:expert|safety)|vessel\s+operations|"
                          r"captain|master\s+mariner"),
    ("insurance and adjusting", r"insurance\s+(?:expert|adjust|claims?\s+handling)|claims?\s+handling|adjuster|"
                                r"bad\s+faith\s+expert|estimator|appraiser"),
    ("construction and property", r"construction\s+expert|roof|building\s+(?:expert|consultant)|contractor\s+expert|architect"),
    ("safety and industry practice", r"safety\s+expert|industry\s+(?:standard|practice)s?\s+expert|human\s+factors|OSHA"),
    ("police practices", r"police\s+practices|use\s+of\s+force\s+expert|law\s+enforcement\s+(?:practices|expert)"),
]
_FIELDS = [(k, re.compile(p, re.I)) for k, p in FIELDS]
_EXPERT = re.compile(r"\bexpert|\bDaubert\b|\bRule\s+702\b", re.I)
_DAUBERT_HEARING = re.compile(r"\b(?:held|conducted|heard)\s+(?:a\s+|an\s+)?(?:Daubert|evidentiary)\s+hearing|"
                              r"\b(?:Daubert|evidentiary)\s+hearing\s+(?:was|were)\s+(?:held|conducted)|"
                              r"\b(?:after|following|at)\s+(?:the\s+|a\s+)?(?:Daubert|evidentiary)\s+hearing\b", re.I)


def expert(text: str) -> dict | None:
    head = text[:12000]
    if len(_EXPERT.findall(head)) < 2:
        return None
    fields = [k for k, rx in _FIELDS if len(rx.findall(head)) >= 1]
    hear = next((s for s in sentences(text) if _DAUBERT_HEARING.search(s) and not _CITE.search(s)), "")
    return {"fields": fields[:4], "hearing": 1 if hear else 0, "q": quote(hear, _DAUBERT_HEARING)}


# ------------------------------------------------------------ reading one ruling
EXPERT_EVENT = re.compile(r"daubert|exclude|expert|limine", re.I)


def read_ruling(o: dict, text: str) -> dict:
    t = clean(text)
    row: dict = {}
    k, q = oral_argument(t)
    if k:
        row["oa"] = [k, q]
    if o.get("r12"):
        r = rule12(t)
        if r["pj"] or r["leave"]:
            row["r12"] = r
    u = unopposed(t)
    if u:
        row["unopposed"] = u
    if o.get("r56"):
        x = cross_motions(t, o.get("event", ""))
        if x:
            row["cross"] = x
        d = rule56d(t)
        if d:
            row["r56d"] = d
    if EXPERT_EVENT.search(o.get("event", "")):
        e = expert(t)
        if e and (e["fields"] or e["hearing"]):
            row["expert"] = e
    return row


# ------------------------------------------------------------ a district judge's ruling on a magistrate judge's R&R
# The decision: adopted (approved and adopted as the Court's opinion, a corrected typo included), modified (adopted in
# part, as modified, with exceptions, or a part declined), rejected (declined in whole). Objections: none (the ruling
# states that no party objected), filed (it states an objection, overrules or sustains one, or reviews de novo on one),
# or "" when it does not say. Read from the sentences that speak of the report and use a decision verb, leaving out the
# standard of review ("may accept, reject, or modify") and the case history ("On April 6, 2023, the Court adopted").
RR_EVENT = re.compile(r"report\s+and\s+recommend", re.I)
_RR_WORD = re.compile(r"\bMagistrate\s+Judge\W{0,2}s\s+(?:Report|findings|recommendation)|\breports?\s+and\s+recommendations?\b|\bR\s?&\s?Rs?\b|\brecommendations?\b|\bfindings\s+and\s+recommendations?\b|"
                      r"\bMagistrate\s+Judge.s\s+(?:Report|findings)|\bthe\s+Report\b", re.I)
_RR_DEC = re.compile(r"\b(?:adopt\w*|approv\w*|accept\w*|reject\w*|declin\w*\s+to\s+(?:adopt|accept)|modif\w*)\b", re.I)
_RR_MAY = re.compile(r"\bmay\s+(?:accept|adopt|reject|modify)|accept,\s+reject,?\s+or\s+modify|reject\s+or\s+modify", re.I)
# A sentence in which the Court decides: these pass even when they cite § 636 or a case.
_RR_STRONG = re.compile(r"\b(?:Court|court|undersigned)\s+.{0,500}?\b(?:ADOPTS|adopts|APPROVES|approves|ACCEPTS|accepts|"
                        r"REJECTS|rejects|DECLINES|declines|will\s+adopt|will\s+not\s+adopt)\b|\b(?:is|are)\s+(?:hereby\s+)?(?:APPROVED\s+and\s+)?(?:ADOPTED|adopted|"
                        r"approved\s+and\s+adopted|REJECTED|NOT\s+ADOPTED)\b|IT\s+IS\s+(?:FURTHER\s+)?ORDERED\s+that\s+the\s+(?:Magistrate|Report|R\s?&\s?R|Findings)", re.I)
_RR_STD = re.compile(r"\bmay\s+(?:accept|adopt|reject|modify)|accept,\s+reject,?\s+or\s+modify|reject\s+or\s+modify|\bmust\s+(?:determine|review|make)|"
                     r"\bshall\s+make|standard\s+of\s+review|\bneed\s+only\b|Fifth\s+Circuit|§\s?636|Fed\.\s?R\.\s?Civ\.\s?P\.\s?72|\sv\.\s|"
                     r"NOTICE\s+OF\s+RIGHT|failure\s+to\s+file\s+written\s+objections\s+to\s+the\s+proposed|\bwithin\s+(?:14|fourteen)\s+days\s+after\s+being\s+served", re.I)
_RR_PAST = re.compile(r"\bThereafter\b|\b(?:requests?|asks?|urges?)\s+(?:that\s+)?(?:this\s+|the\s+)?Court\s+(?:to\s+)?(?:reject|adopt|decline)|"
                      r"\bCourt\s+(?:had\s+)?(?:approved\s+and\s+)?adopted\b|\(adopting\b|\bSee\s+R(?:ec)?\.\s?Docs?\.|\b(?:previously|earlier|prior|already)\b[^.]{0,60}\b(?:adopted|approved)|\b(?:On|By)\s+(?:order\s+(?:dated|of)\s+)?"
                      r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4},?\s+"
                      r"(?:the\s+)?(?:District\s+)?Court\s+(?:adopted|approved)|\bthe\s+(?:District\s+)?Court\s+adopted\s+(?:the\s+)?(?:Magistrate|Report|R)"
                      r"|recommend(?:s|ed|ing)?\s+that\s+(?:the\s+)?(?:\w+\s+){0,6}(?:brief|motion|claim)s?\s+be\s+(?:rejected|adopted)", re.I)
_RR_REJ = re.compile(r"\b(?:declin\w*|refus\w*)\s+to\s+(?:adopt|accept)|\breject(?:s|ed)?\s+the\s+(?:Magistrate|Report|R\s?&\s?R|recommendation)|"
                     r"\b(?:Report|R\s?&\s?R|Recommendation)s?\s+(?:is|are)\s+(?:hereby\s+)?(?:REJECTED|NOT\s+ADOPTED)|\b(?:does|will)\s+not\s+(?:adopt|accept)", re.I)
_RR_PART = re.compile(r"\b(?:adopt\w*|approv\w*|accept\w*)\b(?:(?!\bthat\b|\b[Mm]otions?\b|\bclaims?\b|\bobjections?\b|\bbe\b)[^.;]){0,140}?(?:\bin\s+part\b|\bas\s+modified\b|\bexcept\s+(?:that|as|for|to)\b|"
                      r"\binsofar\s+as\b|\bto\s+the\s+extent\b|\bwith\s+(?:the\s+following\s+|one\s+|two\s+|certain\s+|a\s+)?(?:exceptions?|modifications?|changes?)\b|"
                      r"\bsave\s+and\s+except\b)|\bmodif(?:y|ies)\b[^.;]{0,40}?\b(?:Report|R\s?&\s?R|recommend\w*|conclusions?|findings|disposition)|"
                      r"\b(?:ADOPTED|APPROVED|ACCEPTED)\s+IN\s+PART\b|\brejects?\s+in\s+part\b|\bin\s+part\s+(?:and\s+)?(?:rejects?|modifies|declines)", re.I)
_RR_TYPO = re.compile(r"\bcorrect(?:ion|ed|s)?\b[^.]{0,120}\b(?:date|page|line|typographical|sentence|read|should\s+read)|typographical", re.I)
_RR_ADOPT = re.compile(r"\b(?:adopt(?:s|ed|ing)?|approv(?:es|ed)|accept(?:s|ed))\b", re.I)
_OBJ_NONE = re.compile(r"\bfail\w*\s+(?:\w+\s+){0,5}to\s+(?:file|lodge|submit|make)\s+(?:any\s+|an\s+|timely\s+|written\s+)*objections?|"
                       r"\bno\s+(?:timely\s+|written\s+)*objections?\b|\b(?:has|have|had|did)\s+not\s+(?:\w+\s+)?(?:file[ds]?|lodge[ds]?|object|ma[dk]e)\b|"
                       r"\bnot\s+objected\b|\bwithout\s+objection|\bno\s+party\b|\babsence\s+of\s+(?:any\s+)?(?:timely\s+)?objections?|"
                       r"\bneither\s+(?:party|side)\b|\bnone\s+(?:have|has)\s+been\s+filed", re.I)
_OBJ_FILED = re.compile(r"\boverrul\w*|\bsustain\w*|\bobjects?\s+to\b|\bobjected\b|\bobjections?\s+(?:\(|\w+\s+){0,6}(?:R\.\s?Docs?|Rec\.\s?Docs?|ECF|filed|to\s+the)|"
                        r"\b(?:filed|lodged|timely|raises?|raised|his|her|their|its|plaintiff.s|defendant.s|petitioner.s)\s+(?:\w+\s+){0,2}objections?|"
                        r"\bde\s+novo\b", re.I)
_OBJ_SPOKEN = re.compile(r"\bobject", re.I)
_OBJ_NOTICE = re.compile(r"NOTICE\s+OF\s+RIGHT|within\s+(?:14|fourteen)\s+days\s+after\s+being\s+served|shall\s+bar\s+that\s+party|"
                         r"\bmay\s+(?:file|serve)\s+(?:specific\s+)?(?:written\s+)?objections|\bwhen\s+(?:a\s+party|no\s+timely)|\bif\s+(?:a|no)\s+(?:party|timely|objection)", re.I)
RR_DECISIONS = ("adopted", "modified", "rejected")
RR_QUOTE = 240


def rr_ruling(text: str, strict: bool = False) -> dict | None:
    """What a district judge's ruling on a report and recommendation states: {"d": adopted|modified|rejected,
    "obj": none|filed|"", "q": the decision's words, "oq": the objection's words}; None when no sentence decides.
    strict (a ruling whose event does not name an R&R): a sentence must decide in the present tense (_RR_STRONG)."""
    t = clean(text)
    head = t[:700]
    if re.search(r"\bREPORT\s+AND\s+RECOMMENDATIONS?\b", head) and not re.search(r"\bORDER\s+ADOPTING|\bADOPT", head) \
            and re.search(r"UNITED\s+STATES\s+MAGISTRATE\s+JUDGE\s*(?:Case|$)", t[-400:]):
        return None
    ss = sentences(t)
    dec = [s for s in ss if _RR_DEC.search(s) and _RR_WORD.search(s) and not _RR_PAST.search(s)
           and ((_RR_STRONG.search(s) and not _RR_MAY.search(s)) or not _RR_STD.search(s))]
    if strict:
        dec = [s for s in dec if _RR_STRONG.search(s)]
    if not dec:
        return None
    j = " ".join(dec)
    rej = _RR_REJ.search(j)
    rest = _RR_REJ.sub(" ", j)
    part = _RR_PART.search(rest) if not _RR_TYPO.search(rest) or re.search(r"\bin\s+part\b|as\s+modified", rest, re.I) else None
    ad = _RR_ADOPT.search(rest)
    if rej and not ad:
        d, rx = "rejected", _RR_REJ
    elif rej or part:
        d, rx = "modified", (_RR_PART if part else _RR_REJ)
    elif ad:
        d, rx = "adopted", _RR_ADOPT
    else:
        return None
    s1 = next((s for s in dec if rx.search(s)), dec[0])
    obs = [s for s in ss if _OBJ_SPOKEN.search(s) and not _RR_MAY.search(s) and not _RR_PAST.search(s) and not _OBJ_NOTICE.search(s)]
    none = [s for s in obs if _OBJ_NONE.search(s) and not re.search(r"\boverrul|\bsustain", s, re.I)]
    filed = [s for s in obs if _OBJ_FILED.search(s) and s not in none]
    if filed and (not none or re.search(r"\boverrul|\bsustain|\bde\s+novo", " ".join(filed), re.I)):
        obj, oq = "filed", quote(filed[0], _OBJ_FILED)
    elif none:
        obj, oq = "none", quote(none[0], _OBJ_NONE)
    else:
        obj, oq = "", ""
    row = {"d": d, "obj": obj, "q": quote(s1, rx, RR_QUOTE)}
    if oq and not (obj == "none" and _OBJ_NONE.search(s1)):
        row["oq"] = quote(filed[0] if obj == "filed" else none[0], _OBJ_FILED if obj == "filed" else _OBJ_NONE, RR_QUOTE)
    return row


def rr_candidate(o: dict, has_prior_rr: bool) -> bool:
    """A district judge's written ruling that may decide an R&R: its event names one, or the case has an earlier R&R."""
    return bool(RR_EVENT.search(o.get("event", "")) or has_prior_rr)


# ------------------------------------------------------------ docket events
DOCKET_KINDS = {
    "oa_request": re.compile(r"^Request/Statement of Oral Argument$", re.I),
    "hearing_set": re.compile(r"^Order Setting/Resetting Hearing on Motion$|^Order on Motion for Hearing$", re.I),
    "hearing_held": re.compile(r"^Motion Hearing$|^Evidentiary Hearing$", re.I),
    "hearings_ended": re.compile(r"^Terminate Hearings$|^Terminate Deadlines and Hearings$", re.I),
}


def docket_kinds(event: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\s+AND\s+", event or "")]
    return [k for k, rx in DOCKET_KINDS.items() if any(rx.match(p) for p in parts)]


def docket_events(store: dict, feed: list[dict], hearings: list[dict], orders: list[dict]) -> None:
    ev = {tuple(e[:5]): e for e in store.get("events", [])}

    def add(date, case, doc, judge, kind, extra=""):
        if not case or not date:
            return
        k = (date, case, str(doc or ""), judge or "", kind)
        ev.setdefault(k, [date, case, str(doc or ""), judge or "", kind, extra])
    for r in feed:
        for k in docket_kinds(r.get("event", "")):
            add(str(r.get("at", ""))[:10], r.get("case", ""), r.get("doc", ""), r.get("judge", ""), k)
    for r in orders:
        if str(r.get("date", "")) < "2026-09-17":
            continue
        for k in docket_kinds(r.get("event", "")):
            if k == "hearing_set":
                add(r.get("date", ""), r.get("case", ""), r.get("doc", ""), r.get("judge", ""), k)
    for h in hearings:
        what = str(h.get("what") or "").lower()
        if h.get("crim") or not h.get("case") or h.get("cancelled"):
            continue
        if h.get("src") == "court_calendar" and what in ("oral argument", "motion hearing"):
            add(h.get("date", ""), h["case"], "", h.get("mj") or h.get("judge", ""), "oa_calendar", (h.get("time") or "") + " " + (h.get("room") or ""))
        elif h.get("src") == "minute_entry" and what in ("motion hearing", "evidentiary hearing", "oral argument"):
            add(h.get("date", ""), h["case"], str(h.get("doc") or ""), h.get("judge", ""), "hearing_held")
    store["events"] = sorted(ev.values(), key=lambda e: (e[0], e[1], e[4], e[2]))


# ------------------------------------------------------------ the pass
def _lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    raw = path.read_text()
    try:
        d = json.loads(raw)
        return d if isinstance(d, list) else []
    except ValueError:
        return [json.loads(l.rstrip(",\n")) for l in raw.splitlines() if l.startswith("{")]


def _load(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def update(data: Path, texts: Path, today: str, rebuild: bool = False, feeds: list[list[dict]] | None = None) -> dict:
    """Read the rulings not yet read and add the docket events; write data/procedure.json (what the site loads) and
    data/procedure_cache.json (which text of each ruling was read) only when either changed."""
    out_path, cache_path = data / "procedure.json", data / "procedure_cache.json"
    store = {} if rebuild else _load(out_path, {})
    cache = {} if rebuild else _load(cache_path, {})
    if store.get("v") != READER or cache.get("v") != READER:
        store, cache = {"events": store.get("events", [])}, {}
    rulings = dict(store.get("rulings", {}))
    read = dict(cache.get("read", {}))
    ops = _lines(data / "opinions.json")
    mj = {(r["case"], r["doc"]) for r in (_load(data / "magistrates.json", {}).get("opinions") or []) if not r.get("rr")}
    index = _load(texts / "index.json", {})
    changed, keep = 0, set()
    for o in ops:
        key = o["case"] + "|" + o["doc"]
        if o.get("rr") or (o["case"], o["doc"]) in mj:
            continue
        if not (o.get("r12") or o.get("r56") or re.search(r"\bmotion|\bOrder\s+on\b", o.get("event", ""), re.I)):
            continue
        sig = str((index.get(key) or {}).get("chars", ""))
        keep.add(key)
        if read.get(key) == sig:
            continue
        f = texts / (o["case"].replace(":", "_") + "_" + o["doc"] + ".txt")
        if not f.exists():
            continue
        try:
            row = read_ruling(o, f.read_text(errors="ignore"))
        except Exception as e:  # noqa: BLE001 - one unreadable ruling must not stop the pass
            print(f"procedure: {key} not read: {e}", file=sys.stderr)
            continue
        read[key] = sig
        if row:
            rulings[key] = row
        else:
            rulings.pop(key, None)
        changed += 1
    # Rulings on R&Rs: a district judge's written ruling whose event names an R&R, or any later ruling in a case with a
    # roster magistrate judge's R&R on file, read strictly. Joined to the latest R&R on file before it.
    rr_of = {}
    for r in (_load(data / "magistrates.json", {}).get("opinions") or []):
        if r.get("rr"):
            rr_of.setdefault(r["case"], []).append(r)
    rrs = dict(store.get("rr", {}))
    for o in ops:
        key = o["case"] + "|" + o["doc"]
        if o.get("rr") or (o["case"], o["doc"]) in mj:
            continue
        prior = sorted((r for r in rr_of.get(o["case"], []) if r["date"] <= o["date"] and r["doc"] != o["doc"]),
                       key=lambda r: (r["date"], int(r["doc"]) if str(r["doc"]).isdigit() else 0))
        ev = bool(RR_EVENT.search(o.get("event", "")))
        if not (ev or prior):
            continue
        ck = "rr|" + key
        sig = str((index.get(key) or {}).get("chars", "")) + ("|" + prior[-1]["doc"] if prior else "")
        keep.add(ck)
        if read.get(ck) == sig:
            if key in rrs:
                keep.add("rr:" + key)
            continue
        f = texts / (o["case"].replace(":", "_") + "_" + o["doc"] + ".txt")
        if not f.exists():
            continue
        try:
            r = rr_ruling(f.read_text(errors="ignore"), strict=not ev)
        except Exception as e:  # noqa: BLE001
            print(f"procedure: {key} R&R not read: {e}", file=sys.stderr)
            continue
        read[ck] = sig
        changed += 1
        if not r:
            rrs.pop(key, None)
            continue
        if prior:
            p = prior[-1]
            r.update({"rr": p["doc"], "mj": p.get("mj", ""), "about": p.get("about", ""), "rd": p["date"]})
        rrs[key] = r
        keep.add("rr:" + key)
    rrs = {k: v for k, v in rrs.items() if "rr:" + k in keep}
    rulings = {k: v for k, v in rulings.items() if k in keep}
    read = {k: v for k, v in read.items() if k in keep}
    feed = _lines(data / "feed.json")
    for extra in feeds or []:
        feed = feed + extra
    docket_events(store, feed, _lines(data / "hearings.json"), _lines(data / "orders.json"))
    body = {"v": READER, "built": store.get("built", today), "feed_since": FEED_SINCE, "events": store["events"],
            "rulings": dict(sorted(rulings.items())), "rr": dict(sorted(rrs.items()))}
    prev = _load(out_path, {})
    if any(prev.get(k) != body.get(k) for k in ("v", "feed_since", "events", "rulings", "rr")):
        body["built"] = today
        out_path.write_text(json.dumps(body, separators=(",", ":"), ensure_ascii=False) + "\n")
    new_cache = {"v": READER, "read": dict(sorted(read.items()))}
    if _load(cache_path, {}) != new_cache:
        cache_path.write_text(json.dumps(new_cache, separators=(",", ":")) + "\n")
    return {"read": changed, "rulings": len(rulings), "rr": len(rrs), "events": len(store["events"])}


def main(argv: list[str]) -> int:
    rebuild = "--rebuild" in argv
    feeds = []
    if "--feed" in argv:
        for p in argv[argv.index("--feed") + 1:]:
            if p.startswith("--"):
                break
            feeds.append(_lines(Path(p)))
    r = update(ROOT / "data", ROOT / "opinions_text", dt.date.today().isoformat(), rebuild, feeds)
    print(json.dumps(r))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
