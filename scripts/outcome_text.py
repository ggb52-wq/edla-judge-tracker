"""Read what a ruling did to a motion, from CM/ECF docket text or from an order's decretal language.

Outcomes describe the motion, not a party: "granted" means the motion was granted, whoever filed it.
  granted        the motion was granted
  granted_leave  the motion was granted and the order gave leave to amend
  partial        granted in part and denied in part, or granted as to some relief and denied as to the rest
  denied         the motion was denied
  denied_wop     the motion was denied without prejudice
  mixed          several motions were decided different ways and the ruling type does not say which one counts
  moot           the motion was denied or dismissed as moot
  other          anything else (entered by hand only)
  unclear        the order text was read and no outcome was found (written by the updater so it does not re-read it)

A ruling can decide several motions. per_motion() reads each motion a docket number names, and principal() picks the
motions the ruling is counted for (its Rule 12 or Rule 56 motions, or the motions its event names), so one ruling's
outcome is never another motion's (Campbell v. Howard, 2:25-cv-01500 doc 7: the plaintiffs' stipulation of dismissal was
granted and the defendants' Rule 12(b)(1) motion denied as moot; until Dec. 23, 2026 the ruling counted as a granted
Rule 12 ruling).
"""
from __future__ import annotations

import re

# A ruling on a motion names one in its event ("Order on Motion to Dismiss"); update.rules_on_motion() and the site's
# isMotion() use the same words.
MOTION_RE = re.compile(r"\bmotion\s+(?:to|for|in)\b", re.I)
VALUES = ("granted", "granted_leave", "partial", "denied", "denied_wop", "mixed", "moot", "other", "unclear")
FAMILY = {"granted_leave": "granted", "denied_wop": "denied"}

# The text a reader picks on the issue form, mapped to the stored value.
FORM_LABELS = {
    "granted": "granted", "granted with leave to amend": "granted_leave", "granted in part": "partial", "denied": "denied",
    "denied without prejudice": "denied_wop", "mixed (several motions)": "mixed",
    "moot": "moot", "other": "other", "not determined": "unclear",
}

_VERDICT = re.compile(r"\b(grant(?:ed|ing|s)|den(?:ied|ying|ies))\b(\s+in\s+part|\s+(?:as|for\s+being)\s+moot)?", re.I)
_MOOT = re.compile(r"\b(?:finding\s+as\s+moot|moot(?:ed|ing)?)\b", re.I)
_WOP = re.compile(r"\bwithout\s+prejudice\b", re.I)
_LEAVE_YES = re.compile(r"\b(?:with\s+leave\s+to\s+amend|leave\s+to\s+amend\s+is\s+granted|granted\s+leave\s+to\s+amend|"
                        r"may\s+(?:file\s+an?\s+)?amend|shall\s+have\s+\w+\s+days\s+to\s+(?:file\s+an?\s+)?amend)", re.I)
_LEAVE_NO = re.compile(r"\b(?:without\s+leave\s+to\s+amend|leave\s+to\s+amend\s+is\s+denied|with\s+prejudice)\b", re.I)
# One motion decided both ways in one sentence: "GRANTED as to the Title VII claim and DENIED in all other respects",
# "DENIED insofar as ... and GRANTED otherwise". The second verb must follow a limiting phrase after the first, or be
# followed by "in all other respects" and the like, with no other motion or request named between the two.
_LIMIT = r"\s*,?\s*(?:only\s+)?(?:as\s+to|insofar\s+as|to\s+the\s+extent|with\s+respect\s+to|as\s+it\s+(?:relates|pertains)\s+to)\b"
_BETWEEN = r"(?:(?!\bmotions?\b|\brequests?\b|\bIT\s+IS\b)[^;])*?"
_OTHER_VERB = r"\b(grant(?:ed|s)|den(?:ied|ies))\b"
_REST = r"\s*,?\s*(?:in\s+all\s+(?:other|remaining)\s+(?:respects|regards|aspects)|in\s+every\s+other\s+respect|as\s+to\s+all\s+(?:other|remaining)|otherwise)\b"
_SPLIT_RULING = re.compile(_LIMIT + _BETWEEN + r"\band\s+(?:is\s+)?" + _OTHER_VERB, re.I)
_REST_DENIED = re.compile(_BETWEEN + r"\band\s+(?:is\s+)?" + _OTHER_VERB + _REST, re.I)
_MOTION = re.compile(r"\bmotions?\b", re.I)
_DECRETAL = re.compile(r"\bIT\s+IS\s+(?:FURTHER\s+|HEREBY\s+|SO\s+|ALSO\s+)*ORDERED\b", re.I)
_CONCLUSION = re.compile(r"\b(?:accordingly|for\s+(?:the\s+)?(?:foregoing|above|these|those|stated)\s+reasons)\b", re.I)
# CM/ECF docket text starts each ruling with its verb ("granting 12 Motion ...; denying 14 Motion ..."). "granting in part
# and denying in part 20 Motion" is one ruling on one motion, so a verb right after "part and" starts nothing new.
_DOCKET_VERB = re.compile(r"(?<!part and )(?=\b(?:granting|denying|finding\s+as\s+moot|mooting)\b)", re.I)
_FLAG_FOCUS = {
    "r12": r"dismiss|judgment\s+on\s+the\s+pleadings|12\s*\(\s*[bc]\s*\)",
    "r56": r"summary\s+judgment",
}
SEGMENT_CHARS = 400
# Not the ruling's own words: the CM/ECF stamp atop each page ("Case 2:24-cv-02118-WJC-MBN Document 39 Filed 10/02/26
# Page 7 of 8"), which names the order's own docket number, and citation parentheticals describing another court's
# ruling ("(denying summary judgment where ...)").
_STAMP = re.compile(r"(?:Case\s+\d:\d{2}-[a-z]{2}-\d+\S*\s+)?Document\s*\d{1,5}(?:-\d+)?\s*Filed\s*\d{1,2}/\d{1,2}/\d{2,4}"
                    r"(?:\s*Page\s*\d+\s*of\s*\d+)?", re.I)
_CITED_RULING = re.compile(r"\(\s*(?:granting|denying)\b[^()]*\)", re.I)


def unspace(text: str) -> str:
    """Put back together the lines whose letters a PDF spaced out ("I T  I S  O R D E R E D  t h a t": letters one space
    apart, words two), as in the decretal paragraph of 2:25-cv-02354 doc 52. Other lines are left as they are."""
    if not re.search(r"\S \S \S \S", text or ""):
        return text or ""
    out = []
    for line in text.split("\n"):
        toks = [t for t in line.split(" ") if t]
        if len(toks) >= 6 and sum(len(t) == 1 for t in toks) >= 0.8 * len(toks):
            line = " ".join(w.replace(" ", "") for w in re.split(r" {2,}", line.strip()))
        out.append(line)
    return "\n".join(out)


# What the ruling is on, from its docket event, for verdicts written without "granted" or "denied": a review of a
# magistrate judge's order ("the Magistrate Judge's Order is AFFIRMED": the motion for review is denied), a stay, a
# continuance, and fees or costs ("fees are fixed at $128,375": the motion is granted). On a review or a fee motion the
# decretal paragraph often names the order under review or the fees, not the motion, so those words also mark a paragraph
# worth reading, unless the ruling is counted as a Rule 12 or Rule 56 ruling.
_CONTEXTS = (
    ("review", re.compile(r"appeal\s+of\s+(?:the\s+)?magistrate|review\s+of\s+(?:the\s+)?magistrate|magistrate\s+judge'?s?\s+"
                          r"(?:decision|order|ruling)|\bobjections?\b", re.I), r"magistrate|objection"),
    ("stay", re.compile(r"\bmotion\s+to\s+stay\b", re.I), ""),
    ("continue", re.compile(r"\bmotion\s+to\s+continue\b", re.I), ""),
    ("fees", re.compile(r"\bfees\b|\bcosts\b|garnish", re.I), r"fees|costs|garnish|\$"),
)


def context(event: str) -> frozenset:
    return frozenset(name for name, rx, _ in _CONTEXTS if rx.search(event or ""))


# A motion itself dismissed ("the motion for reconsideration is DISMISSED for lack of jurisdiction") is denied; dismissed
# without prejudice or as premature, denied without prejudice. Claims, a complaint, or an action dismissed under the
# motion are a grant, read from the verb that decides the motion, so they are passed over here.
_NOT_MOTION = r"\b(?:claims?|complaint|counterclaims?|cross-?claims?|third-party\s+demand|action|suit|lawsuit|case|petition|matter|IT\s+IS)\b"
_MOTION_DISMISSED = re.compile(r"\b(?:motions?|requests?|appeal)\b(?:(?!" + _NOT_MOTION + r")[^;]){0,200}?\b(?:is|are|be|stands?)\s+"
                               r"(?:hereby\s+|herewith\s+|therefore\s+|accordingly\s+|also\s+)?dismissed\b(?P<tail>[^.;]{0,80})", re.I)
_DISMISSES_MOTION = re.compile(r"\bdismiss(?:es|ed)\s+(?:(?:the|all|each|both|pending|its|his|her|their|[\w.]+['’]s?)\s+){0,4}"
                               r"motions?\b(?P<tail>[^.;]{0,80})", re.I)
# "the pending Motions to Dismiss in the above-captioned matter be DISMISSED WITHOUT PREJUDICE" (2:26-cv-00132 doc 39)
_WHERE = re.compile(r"\b(?:in|from)\s+(?:the\s+)?(?:above[- ](?:captioned|entitled)|captioned|instant|present|this)\s+"
                    r"(?:matter|case|action|suit|proceeding|lawsuit)\b", re.I)
_WOP_TAIL = re.compile(r"\bwithout\s+prejudice\b|\bas\s+premature\b", re.I)
_REVIEW_LOSS = re.compile(r"\b(?:affirm(?:ed|s|ing)|overrul(?:ed|es)|upheld|upholds)\b|\b(?:not|neither)\s+clearly\s+erroneous\b|"
                          r"\bnot\s+contrary\s+to\s+law\b", re.I)
_REVIEW_WIN = re.compile(r"\b(?:revers(?:ed|es)|vacat(?:ed|es)|sustain(?:ed|s)|modif(?:ied|ies))\b|\bset\s+aside\b", re.I)
_REVIEWED = re.compile(r"\bmagistrate\s+judge|\bobjections?\b", re.I)
# "the Court grants the request for attorneys' fees in part": "in part" after the motion's name, in the same clause.
# "is GRANTED, in part , as to Plaintiffs' claims for mental anguish ... and otherwise DENIED" (2:25-cv-00866 doc 71)
_IN_PART_AFTER = re.compile(r"\s*,\s*in\s+part\b|[^,;.]{0,80}?\bin\s+part\b", re.I)
_STAYED = re.compile(r"\b(?:is|are|be|hereby|herein)\s+(?:hereby\s+|further\s+)?stayed\b|\bstays\s+(?:this|the|all)\b", re.I)
_CONTINUED = re.compile(r"\b(?:is|are|be)\s+(?:hereby\s+)?(?:continued|reset)\b", re.I)
_FIXED = re.compile(r"\b(?:fixed|awarded|set)\s+(?:at|in\s+the\s+(?:amount|sum)\s+of)\s+\$|\baward(?:s|ed)?\b[^.;]{0,80}?\$\s?\d", re.I)


def _review(segment: str) -> str:
    """The verdict on a motion to review a magistrate judge's order: affirmed or overruled is a denial, reversed, vacated,
    or sustained a grant, both a partial grant."""
    loss, win = _REVIEW_LOSS.search(segment), _REVIEW_WIN.search(segment)
    if loss and win:
        return "partial"
    return "denied" if loss else "granted" if win else ""


def _unworded(segment: str, ctx: frozenset) -> str:
    """A verdict written without "granted" or "denied", or ""."""
    segment = _WHERE.sub(" ", segment)
    m = _MOTION_DISMISSED.search(segment) or _DISMISSES_MOTION.search(segment)
    if m:
        return "denied_wop" if _WOP_TAIL.search(m.group("tail") or "") else "denied"
    if "review" in ctx and (v := _review(segment)):
        return v
    if ("stay" in ctx and _STAYED.search(segment)) or ("continue" in ctx and _CONTINUED.search(segment)) \
            or ("fees" in ctx and _FIXED.search(segment)):
        return "granted"
    return ""


def _focus(event: str, r12: int, r56: int) -> tuple[re.Pattern | None, int]:
    """Words naming the motion this ruling is counted for: the Rule 12/56 flags first, else the event's own motion names."""
    terms = [_FLAG_FOCUS[k] for k, on in (("r12", r12), ("r56", r56)) if on]
    if not terms:
        for name in re.findall(r"motion\s+(?:to|for|in)\s+([a-z][a-z ]*?)(?=\s*(?:/|,|\(|$|\band\b))", (event or "").lower()):
            words = name.split()[:3]
            if words and words[0] not in ("miscellaneous", "leave"):
                terms.append(r"\s+".join(map(re.escape, words)))
    kinds = len(set(terms))
    if not (r12 or r56):
        terms += [extra for name, _, extra in _CONTEXTS if extra and name in context(event)]
    terms = list(dict.fromkeys(terms))
    return (re.compile("|".join(terms), re.I) if terms else None), kinds


def _verdict(segment: str, ctx: frozenset = frozenset()) -> str:
    if "review" in ctx and _REVIEWED.search(segment) and (v := _review(segment)):
        # "The Magistrate Judge's order granting limited expedited discovery is neither clearly erroneous nor unreasonable":
        # the verb that counts is the review's, not the one describing the order under review (2:22-cv-02822 doc 28).
        return v
    m = _VERDICT.search(segment)
    moot = _MOOT.search(segment)
    if moot and (not m or moot.start() < m.end() + 12):
        return "moot"
    if not m:
        return _unworded(segment, ctx)
    tail = (m.group(2) or "").lower()
    if "part" in tail or _IN_PART_AFTER.match(segment[m.end():]):
        return "partial"
    if "moot" in tail:
        return "moot"
    after = segment[m.end():]
    split = _SPLIT_RULING.match(after) or _REST_DENIED.match(after)
    if split and split.group(1)[0].lower() != m.group(1)[0].lower():
        return "partial"
    if m.group(1).lower().startswith("grant"):
        return "granted_leave" if _LEAVE_YES.search(after) and not _LEAVE_NO.search(after) else "granted"
    return "denied_wop" if _WOP.search(after[:80]) else "denied"


# Docket text written as decretal paragraphs ("ORDER AND REASONS: IT IS ORDERED that ... IT IS FURTHER ORDERED that ...")
# is read one paragraph at a time, as an order is.
_DOCKET_PARA = re.compile(r"(?=\b(?:IT\s+IS\s+(?:FURTHER\s+|HEREBY\s+|ALSO\s+)*ORDERED|FURTHER\s+ORDERED)\b)")


def _segments(text: str, source: str) -> list[str]:
    if source == "docket":
        return [q for p in _DOCKET_PARA.split(text) for q in _DOCKET_VERB.split(p) if q.strip()]
    return [p[:SEGMENT_CHARS] for p in _DECRETAL.split(text)[1:]]


def _conclusion(text: str) -> list[str]:
    """The concluding paragraph ("Accordingly, ...", "For the foregoing reasons, ..."), else the order's last lines."""
    tail = text[-2500:]
    parts = _CONCLUSION.split(tail)[1:]
    return [p[:SEGMENT_CHARS] for p in parts] or [tail[-SEGMENT_CHARS * 2:]]


# The opening paragraph, where many orders state the result before the reasons ("For the following reasons, the Court
# grants the partial motions to dismiss."), read only when the decretal paragraphs and the conclusion state none. A
# sentence about an earlier ruling or another court's is passed over.
_HEADING = re.compile(r"\b(?:ORDER\s+(?:AND|&)\s+REASONS|MEMORANDUM\s+(?:OPINION\s+)?(?:AND|&)\s+ORDER|ORDER\s+AND\s+OPINION|"
                      r"MEMORANDUM\s+(?:OPINION|RULING)|ORDER)\b")
_BODY_START = re.compile(r"\n\s*(?:[IVX]+\.|[1-9]\.|[A-H]\.)?\s*(?:BACKGROUND|FACTUAL|PROCEDURAL|FACTS|LAW\s+AND\s+ANALYSIS|"
                         r"DISCUSSION|LEGAL\s+STANDARD|STANDARD\s+OF\s+REVIEW|ANALYSIS)\b")
_SENTENCE_END = re.compile(r"(?<=[a-z0-9)”\"'’])[.!?]\s+(?=[A-Z(“\"])")
_HISTORY = re.compile(r"\b(?:previously|earlier|prior|formerly|had\s+(?:been\s+)?(?:granted|denied|dismissed)|Fifth\s+Circuit|"
                      r"court\s+of\s+appeals|state\s+court|magistrate\s+judge\s+(?:granted|denied))\b|"
                      # what the motion asks or a description of another order: "Before the Court is ... motion to vacate the order
                      # ... granting defendants' motion" (2:23-cv-01247 doc 69)
                      r"^\s*(?:Before|Pending\s+before|Now\s+before)\s+the\s+Court\b|\border\s+(?:[\w,’'.-]+\s+){0,8}?(?:granting|denying)\b|"
                      # a condition or leave, not the ruling: "Plaintiff may be granted leave to amend" (2:23-cv-01023 doc 61)
                      r"\b(?:may|might|could|would|will)\s+(?:not\s+)?be\s+(?:granted|denied)\b|\bleave\s+to\s+amend\b", re.I)


def _opening(text: str) -> list[str]:
    head = _HEADING.search(text[:6000])
    body = text[head.end() if head else 0:][:2500]
    if (b := _BODY_START.search(body)):
        body = body[:b.start()]
    body = re.sub(r"\s+", " ", body)
    return [s[:SEGMENT_CHARS] for s in _SENTENCE_END.split(body) if not _HISTORY.search(s)]


# The clerk's closing lines of docket text: the signature line, attachments ("(Attachments: # 1 Remand Letter)"), and initials.
_DOCKET_TAIL = re.compile(r"\bSigned\s+by\b.{0,100}?\bon\s+\d{1,2}/\d{1,2}/\d{2,4}.*$|\(Attachments?:[^)]*\)", re.I | re.S)


# "Motion to Reconsider Order Granting Summary Judgment" names an order by its title; the title's verb is not a ruling, so
# it is joined to "Order" where no verdict pattern reads it (2:17-cv-03543 doc 73). "ORDER granting 12 Motion" stays.
_TITLE_VERB = re.compile(r"\b(Order)\s+(Granting|Denying)\b")
_TITLE_VERB_JOINED = re.compile(r"\b(Order)_(Granting|Denying)\b")


# A cited docket number split by the PDF's text layer: "the Motion (R. Doc. 1 0) is GRANTED" (2:26-cv-01227 doc 13;
# 122 such citations in 89 opinions on Dec. 23, 2026). Two numbers cited together are written with a comma or "and".
_SPLIT_REF = re.compile(r"(\b(?:R\.?\s*Docs?\.?|Rec\.?\s*Docs?\.?|ECF\s+(?:Nos?\.?|Docs?\.?))\s*(?:Nos?\.?\s*)?\d{1,3}) (\d{1,3})(?=\s*[)\],;])", re.I)


def _prepared(text: str, source: str) -> str:
    if source == "docket":
        return _TITLE_VERB.sub(r"\1_\2", _DOCKET_TAIL.sub(" ", text))
    text = _SPLIT_REF.sub(r"\1\2", unspace(text))
    return _TITLE_VERB.sub(r"\1_\2", _CITED_RULING.sub(" ", _STAMP.sub(" ", text)))


def combine(found: list[str], one_motion: bool) -> str:
    vals = set(found)
    if len(vals) > 1:
        vals.discard("moot")
    if not vals:
        return ""
    if len({FAMILY.get(v, v) for v in vals}) == 1:
        # One family of verdict: keep the more specific reading when any segment carried it.
        return next((v for v in ("granted_leave", "denied_wop") if v in vals), vals.pop())
    # Granted on some points and denied on others: one motion decided in part, or several motions decided differently.
    return "partial" if one_motion or "partial" in vals else "mixed"


def _picked(text: str, event: str, r12: int, r56: int, source: str):
    """Yield (segments about the motion this ruling is counted for, one_motion) for each place worth reading:
    the "IT IS ORDERED" paragraphs first, then (for an order) the conclusion and the opening paragraph."""
    focus, kinds = _focus(event, r12, r56)
    text = _prepared(text, source)
    tries = [_segments(text, source)] + ([_conclusion(text), _opening(text)] if source == "order" else [])
    for segs in tries:
        focused = [s for s in segs if focus and focus.search(s)]
        yield (focused or [s for s in segs if _MOTION.search(s)]), bool(focused) and kinds == 1


def classify(text: str | None, event: str = "", r12: int = 0, r56: int = 0, source: str = "order") -> str:
    """The outcome of the motion ruling in `text`, or "" when none can be read.

    source "docket": CM/ECF docket text ("ORDER granting 12 Motion to Dismiss ...").
    source "order": the order's full text, read from its "IT IS ORDERED" paragraphs.
    """
    if not text:
        return ""
    ctx = context(event)
    prepared = _prepared(text, source)
    for picked, one_motion in _picked(text, event, r12, r56, source):
        if value := combine([v for s in picked if (v := _verdict(s, ctx))], one_motion):
            return _with_leave(value, prepared, picked)
    return ""


def _with_leave(value: str, prepared: str, picked: list[str]) -> str:
    """A grant with leave to amend stated after the ruling, in a later paragraph ("IT IS ORDERED that the Motion to Dismiss
    is GRANTED. IT IS ORDERED that Plaintiffs may amend the Complaint within 20 days")."""
    if value != "granted" or not picked:
        return value
    at = prepared.find(picked[0][:80])
    rest = prepared[at:] if at >= 0 else ""
    return "granted_leave" if _LEAVE_YES.search(rest) and not _LEAVE_NO.search(rest) else value


# ---------------------------------------------------------------- one reading per motion
# Docket number of a motion: "granting 12 Motion to Dismiss" or "12 , 15 Motion" in docket text; "(R. Doc. 12)",
# "(Rec. Doc. 12)", "R. Docs. 39, 40", "ECF No. 12" or "Doc. 12" beside the motion's name in an order or in docket text.
_DOCKET_MOTION_NO = re.compile(r"\b(\d{1,4})\s+motion\b", re.I)
# The number may not be a rule's or a statute's ("Rule 56 Motion", "Rule 12 motion"), and no sentence may end between the
# number and the motion ("re 39 Judgment. The motion is denied": 39 is the judgment).
# A number before "Order" or "Judgment" names that order or judgment, not a motion ("58 Motion for Reconsideration re 57
# Order on Motion for Summary Judgment": 57 is the order reconsidered, 2:17-cv-03034 doc 60).
_NUMS_BEFORE_MOTION = re.compile(r"(?<!Rule\s)(?<!Rules\s)(?<!§\s)(?<!§)\b(\d{1,5}(?:\s*(?:,|and|&)\s*\d{1,5})*)\s+"
                                 r"(?!(?:(?!motions?\b)[\w'’()/.-]+\s+){0,2}?(?:orders?|judgments?|report)\b)"
                                 r"(?=(?:[\w'’()/.-]{0,29}[\w'’()/-]\s+){0,3}motions?\b)", re.I)
_REF = re.compile(r"\b(?:R\.?\s*Docs?\.?|Rec\.?\s*Docs?\.?|Record\s+Doc(?:ument)?s?\.?|ECF\s+(?:Nos?\.?|Docs?\.?)|Dkt\.?(?:\s*Nos?\.?)?|"
                  r"Docs?\.|Documents?)\s*(?:Nos?\.?\s*)?#?\s*(\d{1,5}(?:\s*(?:,|and|&)\s*(?:R(?:ec)?\.?\s*Doc\.?\s*)?\d{1,5})*)", re.I)
# Clauses of docket text: CM/ECF joins rulings with "; " and starts decretal sentences with "IT IS (FURTHER) ORDERED".
_CLAUSE = re.compile(r";\s+|(?=\b(?:IT\s+IS\s+(?:FURTHER\s+|HEREBY\s+|ALSO\s+)*ORDERED|FURTHER\s+ORDERED|ORDERED\s+that)\b)"
                     r"|(?<!part and )(?=\b(?:granting|denying|finding\s+as\s+moot|mooting|deferring)\b)", re.I)
# "6 Motion to Dismiss Case is GRANTED and 5 Motion ... is DENIED AS MOOT": another motion's number after "and".
# "8 Motion ... is DENIED AS MOOT, 34 Motion ... is GRANTED" as well; a comma inside a list of numbers ("46 , 47 , 48 , 49
# Motions to Dismiss") splits nothing, nor does "and" inside one ("defendants' 101 and 103 motions for summary judgment",
# 2:20-cv-00996 doc 142).
_AND_NEXT = re.compile(r"(?:(?<!\d)\s+and|(?<![\d\s])\s*,(?:\s*and)?)\s+(?=(?:the\s+)?\d{1,5}\s+(?:[\w'’()/.-]{1,30}\s+){0,3}motions?\b)", re.I)
_NUMS = re.compile(r"\d{1,5}")
_ANY_VERDICT = re.compile(r"\b(?:grant(?:ed|ing|s)|den(?:ied|ying|ies)|moot(?:ed)?|dismiss(?:ed|es)|affirm(?:ed|s)|overrul(?:ed|es)|"
                          r"revers(?:ed|es)|vacated|stayed|continued|stricken|struck)\b", re.I)


def _numbers(group: str) -> list[str]:
    return _NUMS.findall(group)


def _names_motion(segment: str, ref: re.Match, motions: list[int]) -> int | None:
    """Where the motion's name starts, when the number `ref` cites is the motion's: a "motion" word comes before it in the
    same sentence, within 220 characters, with no verdict between them. None when the number cites something else (the
    magistrate judge's order under review, the complaint, a footnote: 2:25-cv-00526 doc 253)."""
    before = [p for p in motions if p < ref.start() and ref.start() - p <= 220]
    if not before:
        return None
    start = before[-1]
    # "motion for leave to file a reply memorandum in support of the motion to remand (Rec. Doc. 183)": the number is the
    # outer motion's, so its name starts at the first "motion" of the phrase (2:21-cv-01443 doc 185). A list ("the motion
    # to dismiss and the motion to strike") is not one phrase.
    for p in reversed(before[:-1]):
        gap = segment[p:start]
        if re.search(r"\band\b|[,;]|[a-z]{4,}[.!?]\s", gap) or _ANY_VERDICT.search(gap):
            break
        start = p
    between = segment[start:ref.start()]
    if _ANY_VERDICT.search(between) or re.search(r"[a-z]{4,}[.!?]\s+[A-Z]", between) or _CITES_ORDER.search(between):
        return None
    return start


# "Motion to Reopen Case and this Court's Order and Reasons compelling arbitration (Rec. Doc. 38)": 38 is the order. A number
# after "the ... Order" in a motion's name is the motion's own ("Motion to Modify the Scheduling Order (R. Doc. 60)",
# "Motion for Review of the Magistrate's Order, R. Doc. 122": 2:23-cv-01348 doc 70, 2:25-cv-01248 doc 150).
_CITES_ORDER = re.compile(r"(?:Court|Judge)['’]s\s+(?:[\w,.-]+\s+){0,5}?(?i:orders?|judgments?|rulings?|decisions?|minute\s+entr(?:y|ies)|reports?)\b|"
                          r"\bOrder\s+and\s+Reasons\b|\bReport\s+and\s+Recommendations?\b")


# A motion whose name takes another motion as its object: "129 Motion to Strike Salvage Plaintiffs' Late-Filed 127 Motion",
# "128 MOTION for Extension of Time to File Response/Reply as to 112 MOTION for Summary Judgment".
_TAKES_MOTION = re.compile(r"^\s*(?:[\w'’()/.-]+\s+){0,3}?motion\s+(?:to\s+strike|for\s+leave\s+to\s+file|for\s+(?:an\s+)?extension|"
                           r"to\s+(?:continue|expedite|extend|reset)|for\s+expedited|for\s+oral\s+argument|to\s+reconsider|"
                           r"for\s+reconsideration)\b[^.;]*$", re.I)
# A rule in a list of rules: "Plaintiffs' Rule 59 or 60 motions (R. Docs. 460 ; 461 )" (2:19-cv-11793 doc 501).
_RULE_LIST_BEFORE = re.compile(r"\bRules?\s+\d{1,3}(?:\([a-z0-9]{1,3}\))*\s*(?:,|or|and|&)\s*$", re.I)
# A day of the month: "the December 3, 2024 9 Motion to Dismiss" (2:24-cv-02335 doc 22).
_MONTH_BEFORE = re.compile(r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|"
                           r"Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s*$", re.I)


_WITHDRAWN_BEFORE = re.compile(r"\bto\s+withdraw\s+(?:(?:its|their|his|her|the|document|doc\.?|r\.?\s*doc\.?|rec\.?\s*doc\.?|"
                               r"record\s+doc(?:ument)?\.?|no\.?)\s*){0,2}$", re.I)


def _nested(gap: str) -> bool:
    """True when the text between two numbered motions is the first motion's name and the second is its object. A list
    is not ("108 Motion for Leave to File and Plaintiff's 113 Motion for Summary Judgment are DENIED", 2:24-cv-00104
    doc 118)."""
    return bool(_TAKES_MOTION.match(gap)) and not re.search(r"[,;]|\b(?:and|or|as\s+well\s+as)\b", gap, re.I) \
        and not _ANY_VERDICT.search(gap)


# A sentence end in docket text: a period before a capital, unless it ends an abbreviation or an initial ("R. Doc. 12",
# "ABC Co. The"). The Written Opinions Report's docket text often repeats the order's decretal sentences ("defendants'
# Motion for Summary Judgment (Rec. Doc. 77 ) is GRANTED. Plaintiffs Motion for Partial Summary Judgment ... (Rec. Doc.
# 71 ) is DENIED as moot."); until Dec. 24, 2026 the two were read as one, and 71 read granted (2:21-cv-01302 doc 91).
_DOCKET_SENTENCE = re.compile(r"[.!?]\s+(?=[A-Z])")
_NOT_SENTENCE_END = re.compile(r"\b(?:[A-Za-z]|Fed|Civ|Pro|Proc|Rec|Doc|Docs|No|Nos|La|Stat|Ann|Inc|Co|Corp|Ltd|Bros|Assn|Mr|Ms|Mrs|"
                               r"Dr|St|Jr|Sr|vs?|Cir|Supp|Ct|App|Dist|Dept|Gen|Admin|Sec|Jan|Feb|Mar|Apr|Aug|Sept?|Oct|Nov|Dec|"
                               r"Ex|Exh|Id|Nat'l|Int'l|U\.S|L\.L\.C|L\.P|N\.A|P\.C|[A-Z]\.[A-Z])$")


def _docket_sentences(part: str) -> list[str]:
    out, start = [], 0
    for m in _DOCKET_SENTENCE.finditer(part):
        head = part[start:m.start()]
        # an abbreviation, or a period inside a citation ("(R ec. Doc. 52)", 2:17-cv-03649 doc 63)
        if _NOT_SENTENCE_END.search(head[-12:]) or head.count("(") > head.count(")"):
            continue
        out.append(part[start:m.end()])
        start = m.end()
    out.append(part[start:])
    return [s for s in out if s.strip()]


# A verdict word that describes another order, not this ruling: "the magistrate judge's order denying him leave to amend",
# "This Court's prior order, R. Doc. 200, granting in part Avondale's Motion" (2:25-cv-00243 doc 76, 2:25-cv-00555 doc 243).
# "Motion for Summary Judgment and denying 412" is a list, not an order's description (2:22-cv-00504 doc 503).
_ORDER_VERB = re.compile(r"(\b(?:orders?|judgments?|rulings?|decisions?)\b(?:\s*,?\s*(?:R\.?|Rec\.?)\s*Docs?\.?\s*\d{1,5}\s*,?)?\s+"
                         r"(?:(?!(?:and|or|&)\s)[\w’'.-]+\s+){0,3}?)(?=(?:granting|denying)\b)", re.I)
_PRIOR_ORDER = re.compile(r"\b(?:prior|previous|earlier|court['’]s|its|the\s+magistrate\s+judge['’]s)\s+(?:[\w’'.-]+\s+){0,2}?"
                          r"(?:order|judgment|ruling)\b(?:[^.;]|(?<=\bR)\.|(?<=\bRec)\.|(?<=\bDoc)\.|(?<=\bDocs)\.|(?<=\bNo)\.){0,60}$", re.I)
_LAST_VERDICT = re.compile(r"\b(?:grant(?:ed|ing|s)|den(?:ied|ying|ies)|moot(?:ed|ing)?|dismiss(?:ed|es|ing))\b", re.I)
# A ruling's own heading
_OWN_HEADING = re.compile(r"(?:ORDERS?|JUDGMENTS?)\b|(?i:orders?\s*(?:and|&)\s*reasons)\b")
# A motion named after another order's verdict is that order's: "This Court's prior order, R. Doc. 200 , granting in part
# Avondale's Motion for Partial Summary Judgment, R. Doc. 150 , is hereby CLARIFIED" (2:25-cv-00555 doc 243).
_OTHER_ORDERS = re.compile(r"\b_(?:granting|denying)\b(?:(?!\b(?:grant(?:ed|ing|s)|den(?:ied|ying|ies))\b)[^.;]){0,160}$", re.I)
_OWN_VERB_GAP = re.compile(r"\b(?:and|or|is|are|be|was|were|but)\b|[;,]", re.I)
_ENDS_MOOT = re.compile(r"\b(?:as|for\s+being)\s+moot\W*$", re.I)
_VERDICT_CHAIN = re.compile(r"\s+(?:as|for\s+being)\s+|\s+in\s+part\s*,?\s*(?:and|but)\s+", re.I)
_CLAUSE_END = re.compile(r",?\s+and\s|;|\.(?=\s|$)", re.I)


def _own_detail(v: str, own: str) -> str:
    """The detail that a verdict stated before a motion's number takes from the motion's own words, up to the next verdict:
    "denying 51 , 52 Motions to Exclude Expert Testimony without prejudice to the parties' rights to reassert the motions
    at trial" (2:22-cv-03376 doc 57)."""
    w = _LAST_VERDICT.search(own)
    pre = own[:w.start()] if w else own
    if v == "denied" and _WOP.search(pre):
        return "denied_wop"
    if v == "granted" and _LEAVE_YES.search(pre) and not _LEAVE_NO.search(pre):
        return "granted_leave"
    return v


def _first_clause(span: str) -> str:
    """span up to the end of the clause of its first verdict word."""
    v = _LAST_VERDICT.search(span)
    if not v:
        return span
    e = _CLAUSE_END.search(span, v.end())
    return span[:e.start()] if e else span


def _said(text: str) -> str:
    """text with the verdict words that describe another order taken out of reading ("order denying" -> "order _denying").
    The ruling's own heading is not another order: "ORDER AND REASONS granting in part and dismissing as moot in part 78
    Motion in limine" (2:11-cv-01432 doc 96)."""
    return _ORDER_VERB.sub(lambda m: m.group(1) if _OWN_HEADING.match(m.group(1)) or not text[:m.start()].strip()
                           else m.group(1) + "_", text)


# A later sentence that makes the denial one without prejudice: "This denial shall be without prejudice to Stelly's right to
# reassert a motion for leave to amend" (2:23-cv-00772 doc 93). A dismissal without prejudice of claims or a petition
# is not the motion's ("The petition for writ of habeas corpus is DISMISSED without prejudice", 2:21-cv-01207 doc 46).
_TAIL_WOP = re.compile(r"\W*(?:this|the|such|that|said)\s+(?:denial|ruling)\b[^.]{0,60}?\bwithout\s+prejudice\b", re.I)


def _detail(v: str, tail: str) -> str:
    """A grant with leave to amend, or a denial without prejudice, stated in the sentences after the ruling's."""
    if tail and v == "granted" and _LEAVE_YES.search(tail) and not _LEAVE_NO.search(tail):
        return "granted_leave"
    if tail and v == "denied" and _TAIL_WOP.match(tail):
        return "denied_wop"
    return v


def _of(text: str, ctx: frozenset) -> str:
    text = _said(text)
    return _verdict(text, ctx) if _ANY_VERDICT.search(text) else ""


def _docket_readings(text: str, ctx: frozenset) -> list[tuple[str, str, str]]:
    out = []
    # A semicolon inside a citation joins two numbers; it does not end a clause ("the Defendants' Motions for Summary Judgment
    # (Rec. Doc. 255; Rec. Doc. 262) are GRANTED", 2:22-cv-04587 doc 283).
    prepared = re.sub(r"\([^()]{0,120}\)", lambda m: m.group(0).replace(";", ","), _prepared(text or "", "docket"))
    # a verdict word that describes another order starts no clause ("Motion for Review of the magistrate judge's order
    # denying him leave to amend is GRANTED")
    clauses = _CLAUSE.split(_said(prepared))
    for ci, clause in enumerate(clauses):
        if not clause or not clause.strip():
            continue
        # a clause that describes an earlier order ("This Court's prior order, R. Doc. 200, | granting in part Avondale's
        # Motion for Partial Summary Judgment, R. Doc. 150, is hereby CLARIFIED"): its motion is that order's, not this one's
        if ci and _PRIOR_ORDER.search(clauses[ci - 1] or "") and re.match(r"\s*(?:granting|denying)\b", clause, re.I):
            continue
        lead = _verdict(clause, ctx)
        # A number inside another motion's name is that motion's object ("129 Motion to Strike Salvage Plaintiffs'
        # Late-Filed 127 Motion for Partial Summary Judgment is GRANTED": 127 was stricken, 2:22-cv-02874 doc 135), anywhere
        # in the clause.
        cmarks = [m for m in _NUMS_BEFORE_MOTION.finditer(clause) if not _MONTH_BEFORE.search(clause[:m.start()])
                  and not _RULE_LIST_BEFORE.search(clause[:m.start()])]
        objects = {n for i, m in enumerate(cmarks) if i and _nested(clause[cmarks[i - 1].start():m.start()]) for n in _numbers(m.group(1))}
        # "GRANTS 45 defendants Absobeautly and Edwards's motion to withdraw document 43 MOTION to Dismiss" (2:25-cv-00631
        # doc 58): 43 was withdrawn, not decided
        objects |= {n for m in cmarks if _WITHDRAWN_BEFORE.search(clause[:m.start()]) for n in _numbers(m.group(1))}
        # A sentence's verdict may be stated in the sentences after it that cite no motion ("Defendant Sonic's 10 Motion to
        # Dismiss is GRANTED. Plaintiff may file an amended complaint within 14 days", 2:22-cv-03594 doc 30; "... R. Doc. 88,
        # is DENIED. This denial shall be without prejudice", 2:23-cv-00772 doc 93). A part whose only verdict word is about
        # something else takes the sentence's, else the clause's ("Granting Defendant's 42 Motion in Limine and 43 Motion for
        # Summary Judgment ... The plaintiff's claims are dismissed with prejudice", 2:17-cv-03124 doc 57).
        sentences = _docket_sentences(clause)
        numbered = [bool(_NUMS_BEFORE_MOTION.search(s) or _REF.search(s)) for s in sentences]
        tails = []
        for i in range(len(sentences)):
            j = i + 1
            while j < len(sentences) and not numbered[j]:
                j += 1
            tails.append("".join(sentences[i + 1:j]))
        lead_of = [_of(s, ctx) or _of(s + t, ctx) or lead for s, t in zip(sentences, tails)]
        for i, s in enumerate(sentences):
            parts = _AND_NEXT.split(s)
            for k, part in enumerate(parts):
                tail = tails[i] if k == len(parts) - 1 else ""
                said = part + tail
                v = _detail(_of(part, ctx) or lead_of[i], tail)
                if not v:
                    continue
                motions = [m.start() for m in _MOTION.finditer(said)]
                # Each number with the motion's name after it ("12 Motion to Dismiss"), up to the next number that names
                # one, with the verdict last stated before the number ("The Court DENIES the request for pre-filing
                # injunction ... and DENIES AS MOOT the 18 Motion to Stay Discovery", 2:25-cv-01047 doc 37), else the one
                # after it; or with the name before it ("motion for summary judgment (R. Doc. 18)").
                marks = [m for m in _NUMS_BEFORE_MOTION.finditer(part) if not _MONTH_BEFORE.search(part[:m.start()])
                         and not _RULE_LIST_BEFORE.search(part[:m.start()]) and not _OTHER_ORDERS.search(part[:m.start()])
                         and not set(_numbers(m.group(1))) & objects]
                for mi, m in enumerate(marks):
                    end = marks[mi + 1].start() if mi + 1 < len(marks) else len(part)
                    span = said[m.start():end if mi + 1 < len(marks) else len(said)]
                    before = _said(part[marks[mi - 1].end() if mi else 0:m.start()])
                    last = list(_LAST_VERDICT.finditer(before))
                    # the verdict before the number is the number's own only when nothing but its filer stands between
                    # them: "Brooks's 59 motion ... is DENIED and Defendants' 63 motion ... is GRANTED" (2:21-cv-02280
                    # doc 91) gives 63 the verdict after it
                    if last and _OWN_VERB_GAP.search(before[last[-1].end():]):
                        last = []
                    # and it is the whole run of verdicts: "granting in part and dismissing as moot in part 78 Motion in
                    # limine" (2:11-cv-01432 doc 96) is a partial grant
                    j = len(last) - 1
                    while j > 0 and _VERDICT_CHAIN.fullmatch(before[last[j - 1].end():last[j].start()]):
                        j -= 1
                    own = part[m.start():end]
                    vm = _own_detail(_of(before[last[j].start():], ctx), own) if last else ""
                    vm = vm or _of(own, ctx)
                    vm = _detail(vm, said[len(part):] if mi + 1 == len(marks) else "") if vm else v
                    # "The court DENIES 23 Motion to amend ... as MOOT" (2:24-cv-02385 doc 25); the "as moot" must end the
                    # motion's own clause: "9 motion to dismiss ... is DENIED without prejudice, and Defendant's
                    # alternative request for a more definite statement ... is DENIED as moot" (2:23-cv-05837 doc 19)
                    if FAMILY.get(vm, vm) == "denied" and _ENDS_MOOT.search(_first_clause(span)):
                        vm = "moot"
                    out += [(n, vm, part[m.start():end].strip()) for n in _numbers(m.group(1))]
                for r in _REF.finditer(part):
                    if (start := _names_motion(part, r, motions)) is not None and not _OTHER_ORDERS.search(part[:start]):
                        # the verdict after the citation, up to the next motion: "the motion in limine regarding Dr. Ledet
                        # (Rec. Doc. 107) should be GRANTED, and the motion in limine regarding Dr. Patel (Rec. Doc. 108)
                        # should be GRANTED in part and DENIED in part" (2:21-cv-01806 doc 138)
                        vr = _of(said[r.end():next((p for p in motions if p > r.end()), len(said))], ctx) or v
                        out += [(n, vr, part[start:r.end()].strip()) for n in _numbers(r.group(1)) if n not in objects]
    seen, kept = set(), []
    for n, v, words in out:
        if (n, v) not in seen:
            seen.add((n, v))
            kept.append((n, v, words))
    return kept


# The name after a bare "motion" and its citation: "Plaintiff's motion (Rec. Doc. 43) for reconsideration is DENIED".
_NAME_AFTER = re.compile(r"\)?\s*((?:to|for|in)\s+[^.;:]{1,90}?)(?=\s+(?:is|are|be|was|were|filed|brought|submitted|which|that|"
                         r"seeking|requesting|pursuant|under)\b|[,;.(]|$)", re.I)


def _order_readings(segment: str, ctx: frozenset) -> list[tuple[str, str, str]]:
    """Each docket number cited beside a motion's name in one decretal paragraph, with the verdict the paragraph gives that
    motion: the verdict after the number, up to the next motion; else the next verdict in the paragraph; else the verdict
    before the motion's name. A number cited beside something else (the magistrate judge's order under review, the
    complaint, a footnote) is passed over: the motion's name must come before it in the same sentence, with no verdict
    between them (2:25-cv-00526 doc 253, where the first number in the paragraph was the order under review). A verdict word
    that describes another order is not read ("Plaintiff's motion (Rec. Doc. 47) requesting this Court's review of the
    magistrate judge's order denying him leave to amend", dismissed as moot, 2:25-cv-00243 doc 76)."""
    out = []
    motions = [m.start() for m in _MOTION.finditer(segment)]
    for r in _REF.finditer(segment):
        start = _names_motion(segment, r, motions)
        if start is None:
            continue
        nxt = next((p for p in motions if p > r.end()), len(segment))
        v = _of(segment[r.end():nxt], ctx) or _of(segment[r.end():], ctx) or _of(segment[:start], ctx)
        if v:
            words = segment[start:r.end()]
            if re.fullmatch(r"(?i)motions?\s*\(?\s*", segment[start:r.start()]) and (nm := _NAME_AFTER.match(segment, r.end())):
                words += ") " + nm.group(1)            # a bare "motion": its name follows the citation
            out += [(n, v, words) for n in _numbers(r.group(1))]
    return out


# A footnote that cites a record document ("136 Rec. Doc. 22."), at the start of a line of the order's text.
_FOOTNOTE_CITE = re.compile(r"(?m)^[ \t]*(\d{1,3})[ \t]+(?:See[ \t]+)?(?:R\.|Rec\.|Record|ECF)[ \t]*(?:Doc(?:ument)?s?\.?|Nos?\.?)[ \t]*"
                            r"(?:Nos?\.?[ \t]*)?(\d{1,5}(?:[ \t]*(?:,|and|&)[ \t]*\d{1,5})*)\b")
# A footnote marker set against the words before it ("Defendants' Rule 12(b)(6) Motion to Dismiss First Amended
# Complaint136 is GRANTED"), or one space after them before the verb ("Plaintiff's Motion for Leave to File Second Amended
# Complaint 138 is DENIED"), or after a bare "motion" ("Plaintiff's motion 120 for sanctions is DENIED", 2:23-cv-07048 doc 73):
# Lingle v. Sher Garner, 2:26-cv-00261 doc 63, whose decree cites its three motions only so.
_MARKER = re.compile(r"(?<=[a-z)\]\"'’”])(\d{1,3})(?=[\s,.;:)])|(?<=[a-z]) (\d{1,3})(?=\s+(?:is|are|be|was|were)\b)|"
                     r"(?<=[Mm]otion) (\d{1,3})(?=\s+(?:to|for|in)\s)")
# A number that belongs to the word before it is not a marker: "Rule 12 is", "Count 3 is", "Section 5 is".
_NOT_MARKER = re.compile(r"\b(?:Rules?|Sections?|§+|Art(?:icle)?s?|Titles?|Counts?|Nos?|Docs?|Para(?:graph)?s?|Pages?|pp?|Acts?|"
                         r"Codes?|Vol(?:ume)?s?|Exhibits?|Exh?|Claims?|Interrogator(?:y|ies)|Requests?|Topics?|Items?|"
                         r"Amendments?|Chapters?|Parts?|Phases?|Days?|Years?|Months?|Hours?|Weeks?|Tracts?|Lots?|Units?)\.?\s*$", re.I)
_CITE_BEFORE = re.compile(r"(?:Docs?\.?|Nos?\.?)\s*\d{1,5}(?:\s*(?:,|and|&)\s*\d{1,5})*\s*\)$", re.I)


def footnote_cites(text: str) -> dict[str, str]:
    """Footnote number -> the record document (or list) its footnote cites, the first footnote of each number."""
    out: dict[str, str] = {}
    for m in _FOOTNOTE_CITE.finditer(text or ""):
        out.setdefault(m.group(1), m.group(2))
    return out


def footnoted(text: str, cites: dict[str, str]) -> str:
    """text with each footnote marker set against words replaced by the record document its footnote cites ("Complaint136
    is GRANTED" -> "Complaint (Rec. Doc. 22) is GRANTED"), so a motion cited only by footnote is read by its number. A
    marker after a record cite is left as it is."""
    if not cites:
        return text

    def repl(m: re.Match) -> str:
        n = m.group(1) or m.group(2) or m.group(3)
        if n not in cites:
            return m.group(0)
        before = text[max(0, m.start() - 40):m.start()]
        if _NOT_MARKER.search(before) or _CITE_BEFORE.search(before):
            return m.group(0)
        many = bool(re.search(r"\D", cites[n]))
        return f" (Rec. Doc{'s' if many else ''}. {cites[n]})"
    return _MARKER.sub(repl, text)


def per_motion(text: str | None, event: str = "", source: str = "order", own_doc: str = "") -> list[tuple[str, str, str]]:
    """(docket number, outcome, the words that name the motion) for each motion a docket number in the ruling names, in the
    order the ruling names them. Docket text is read clause by clause; an order, paragraph by paragraph from its
    "IT IS ORDERED" paragraphs, then its conclusion. A number at or above the ruling's own is not a motion it decides. The
    Written Opinions Report's motion links are not a limit: the clerk links the motions an entry terminates, and the text
    can decide more (2:23-cv-06764 doc 188 granted five motions for summary judgment; the report links one)."""
    if not text:
        return []
    ctx = context(event)
    if source == "docket":
        found = _docket_readings(text, ctx)
    else:
        prepared = footnoted(_prepared(text, source), footnote_cites(unspace(text)))
        found = [x for seg in _segments(prepared, source) for x in _order_readings(seg, ctx)]
        if not found:
            found = [x for seg in _conclusion(prepared) for x in _order_readings(seg, ctx)]
    own = int(own_doc) if str(own_doc).isdigit() else None
    by: dict[str, list[tuple[str, str]]] = {}
    for doc, v, words in found:
        if (own is not None and int(doc) >= own) or doc == "0":
            continue
        by.setdefault(doc, []).append((v, words))
    # One motion read in two places ("GRANTED as to Count I" ... "DENIED as to Count II") is one motion decided both ways.
    return [(doc, combine([v for v, _ in got], True), got[0][1]) for doc, got in by.items()]


# The motion a ruling is counted for, among the motions it decides. A Rule 41 motion is not a Rule 12 motion though CM/ECF
# files it as a "Motion to Dismiss": a plaintiff's notice, stipulation, or motion for voluntary dismissal (Rule 41(a)),
# or a defendant's motion to dismiss for failure to prosecute (Rule 41(b)).
_R12_NAME = re.compile(r"dismiss|judgment\s+on\s+the\s+pleadings|12\s*\(\s*[bc]\s*\)|more\s+definite", re.I)
_R56_NAME = re.compile(r"summary\s+judgment|rule\s+56", re.I)
VOLUNTARY_RE = re.compile(r"\bvoluntar\w*\s+(?:motion\s+(?:to|for)\s+)?dismiss|\bstipulat\w*\s+(?:of\s+|for\s+)?(?:voluntary\s+)?dismiss|"
                          r"\bnotice\s+of\s+(?:voluntary\s+)?dismissal|\bRule\s+41\s*\(\s*a\s*\)|\b41\s*\(\s*a\s*\)\s*\(\s*[12]\s*\)", re.I)
# CM/ECF's own event for Rule 41(b) is "Motion to Dismiss for Lack of Prosecution".
PROSECUTE_RE = re.compile(r"\bfail(?:ure|ed|ing)?\s+to\s+prosecute\b|\b(?:want|lack)\s+of\s+prosecution\b|\binvoluntary\s+dismissal\b|"
                          r"\b41\s*\(\s*b\s*\)", re.I)
# Words of a Rule 12 motion: a motion "to dismiss for failure to state a claim and want of prosecution pursuant to
# Rules 12(b)(6) and 41(b)" (2:23-cv-07117 doc 61) stays a Rule 12 motion.
RULE12_WORDS = re.compile(r"\b12\s*\(\s*[bc]\s*\)|\bRule\s+12\b|failure\s+to\s+state|lack\s+of\s+(?:subject[-\s]+matter\s+|personal\s+)?"
                          r"jurisdiction|judgment\s+on\s+the\s+pleadings|insufficient\s+(?:service|process)|improper\s+venue|"
                          r"more\s+definite|prescri(?:bed|ption)|time[-\s]barred|statute\s+of\s+limitations", re.I)


def _rule41(words: str) -> bool:
    """The words of one motion (its name, or its own words in docket text) name Rule 41 and no Rule 12 ground."""
    return bool((VOLUNTARY_RE.search(words) or PROSECUTE_RE.search(words)) and not RULE12_WORDS.search(words))


# A sentence that describes a filing as a Rule 41 request: a motion, or a party who moves, for one within the sentence
# ("Plaintiff Jenna Combel moves to dismiss without prejudice all class action claims ... under Fed. R. Civ. P.
# 41(a)(2)", 2:25-cv-01252 doc 49), or a stipulation or notice of dismissal. A sentence that tells what a party did
# earlier ("Mr. Clement ... has since voluntarily dismissed that party", 2:23-cv-04754 doc 26) is not one.
_R41_TERMS = (r"voluntar\w*\s+(?:motion\s+(?:to|for)\s+)?dismiss|failure\s+to\s+prosecute|(?:want|lack)\s+of\s+prosecution|"
              r"involuntary\s+dismissal|41\s*\(\s*[ab]\s*\)")
_RULE41_DESC = re.compile(r"(?:\bmotions?\b|\bmov(?:e|es|ed|ing)\s+(?:to|for)\b)[^.;]{0,160}?\b(?:" + _R41_TERMS + r")|"
                          r"\bstipulat\w*\s+(?:of\s+|for\s+)?(?:voluntary\s+)?dismiss|\bnotice\s+of\s+(?:voluntary\s+)?dismissal", re.I)
# Periods of citation abbreviations ("Fed. R. Civ. P. 41(b)") end no clause.
_ABBREV_DOT = re.compile(r"\b(Fed|R|Civ|P|Pro|Proc|Rec|Doc|Docs|No|Nos|La|Stat|Ann|Inc|Co|Corp|Ltd|Mr|Ms|Mrs|Dr|St|Jr|v)\.", re.I)


def _describes41(sentence: str) -> bool:
    return bool(_RULE41_DESC.search(_ABBREV_DOT.sub(r"\1", sentence)) and not RULE12_WORDS.search(sentence))


# A motion's own words in a reading: up to its verb or the end of its sentence ("118 Motion of voluntary dismissal without
# prejudice is GRANTED"), so a later sentence ("Given Plaintiff's voluntary dismissal, these claims are dismissed",
# 2:21-cv-02304 doc 53, a Rule 12(b)(6) ruling) does not describe it.
_OWN_WORDS_END = re.compile(r"\s(?:is|are|be|was|were)\s|[.;](?:\s|$)|\b(?:grant\w*|den(?:ied|ying|ies)|moot\w*|dismissed)\b", re.I)


def _own_words(words: str) -> str:
    m = _MOTION.search(words or "")
    if not m:
        return ""
    cut = _OWN_WORDS_END.search(words, m.end())
    return words[:cut.start()] if cut else words


_FILING = re.compile(r"\bmotions?\b|\bstipulat|\bnotice\b|\bmov(?:e|es|ed|ing)\s+(?:to|for)\b", re.I)


def _sentences(text: str) -> list[str]:
    # "R." and "Civ." end no sentence.
    return re.split(r"(?<=[a-z]{3}[.!?])\s+", text)


def rule41_docs(order_text: str | None, readings: list[tuple[str, str, str]], names: dict | None = None,
                text: str = "") -> set[str]:
    """The docket numbers, among the motions the ruling decides, of Rule 41 motions: the motion's name in the Written
    Opinions Report, its own words in the docket text, or the sentence of the order's opening that cites its number
    ("a Joint Stipulation of Dismissal Without Prejudice (R. Doc. 6)", "Motion to Dismiss for Failure to Prosecute. R. Doc.
    19.") say so and do not name a Rule 12 ground. A ruling on one motion to dismiss whose docket text and opening name no
    Rule 12 ground is read from the first sentence that names a motion to dismiss ("Before the Court is a Joint Motion to
    Dismiss Plaintiff's Lawsuit for Failure to Prosecute", 2:22-cv-02377 doc 52)."""
    names = names or {}
    docs = {d for d, _, _ in readings} | set(names)
    own = {d: names.get(d, "") + " " + _own_words(words) for d, _, words in readings}
    out = {d for d, w in own.items() if _rule41(w)}
    # A Rule 12 ground in the motion's own words outweighs the event its filer picked (a "Motion to Dismiss for Lack of
    # Prosecution" brought "pursuant to Federal Rules of Civil Procedure 12(b)(6) and 41(b)", 2:23-cv-07117 doc 61).
    vetoed = {d for d, w in own.items() if RULE12_WORDS.search(w)}
    out |= {d for d, n in names.items() if _rule41(n)}
    head = re.sub(r"\s+", " ", _STAMP.sub(" ", unspace(order_text[:4000]))) if order_text else ""
    last = 0
    for r in _REF.finditer(head):
        window = head[max(last, r.start() - 240):r.start()]
        last = r.end()
        # The sentence that cites the number, or the one before when the citation stands alone after it.
        parts = [p for p in _sentences(window) if p.strip()]
        while len(parts) > 1 and len(parts[-1].strip()) < 4:
            parts.pop()
        if not parts or not _FILING.search(parts[-1]):
            continue
        if RULE12_WORDS.search(parts[-1]):
            vetoed |= set(_numbers(r.group(1)))
        elif _describes41(parts[-1]):
            out |= set(_numbers(r.group(1)))
    dismiss = set(_dismiss_docs(readings, names))
    if len(dismiss) == 1 and not out & dismiss and rule41_text(text, head):
        out |= dismiss
    return (out - vetoed) & docs


def _dismiss_docs(readings, names) -> list[str]:
    words = {d: w for d, _, w in readings}
    return [d for d in dict.fromkeys(list(words) + list(names or {})) if _R12_NAME.search((names or {}).get(d) or words.get(d, ""))]


def rule41_text(text: str, head: str = "") -> bool:
    """True when a ruling's docket text and the opening of its order name no Rule 12 ground and a sentence that names a
    motion to dismiss names Rule 41 ("Before the Court is Defendant's Opposed Motion to Dismiss and for Sanctions,
    requesting that the Court dismiss Plaintiff's claims ... for failure to prosecute", 2:21-cv-01317 doc 35)."""
    whole = (text or "") + " " + (head or "")[:2500]
    if RULE12_WORDS.search(whole):
        return False
    return any(re.search(r"di\s?smiss", x, re.I) and _describes41(x) for x in _sentences(whole))


# The site's motion categories (MCAT_RULES in assets/js/shared.js; keep the two the same): after the Rule 12 and Rule 56
# flags, the first rule whose words appear anywhere in the ruling's event decides the category.
CATEGORY_RULES = (
    ("remand", re.compile(r"remand", re.I)),
    ("limine", re.compile(r"in limine", re.I)),
    ("daubert", re.compile(r"daubert|exclude|expert", re.I)),
    ("arbitration", re.compile(r"arbitrat|a rbitration", re.I)),
    ("discovery", re.compile(r"compel(?!\s+(?:appraisal|mediation|settlement|enforcement|compliance with (?:the )?settlement))|"
                             r"protective order|quash(?!\s+(?:service|jury|summons|(?:the\s+)?indictment))|discovery|deposition|"
                             r"subpoena|interrogator|\bproduc(?:e|tion)\b|requests? for admission|medical examination", re.I)),
    ("injunction", re.compile(r"restraining order|injunction|\btro\b", re.I)),
    ("reconsideration", re.compile(r"reconsider", re.I)),
    ("stay", re.compile(r"motion to stay\b", re.I)),
    ("default", re.compile(r"default", re.I)),
    ("fees", re.compile(r"attorney'?s? fees|\bfees\b", re.I)),
)


def category(event: str, r12: int = 0, r56: int = 0) -> str:
    """The motion category the site counts a ruling under (motionCategory() in assets/js/shared.js)."""
    if r12:
        return "r12"
    if r56:
        return "r56"
    return next((name for name, rx in CATEGORY_RULES if rx.search(event or "")), "othermotion")


def principal(readings: list[tuple[str, str, str]], event: str = "", r12: int = 0, r56: int = 0,
              names: dict | None = None, rule41: set | frozenset = frozenset()) -> list[tuple[str, str]]:
    """The readings this ruling is counted for: the motions of the category the site counts it under (its Rule 12 motions
    on a Rule 12 ruling, a Rule 41 motion left out; its Rule 56 motions on a Rule 56 ruling; its motions to remand on
    a remand ruling); on a ruling in no named category, the motions its event names. A ruling counted for a motion that
    no number names returns none, and is then read as a whole."""
    return [(d, v) for d, v, _ in _counted(readings, event, r12, r56, names, rule41)[0]]


def _counted(readings, event, r12, r56, names, rule41):
    """principal() with each motion's own name, and whether the readings name every motion of the ruling's category that
    its event lists (when one is missing, the readings found are not the whole ruling)."""
    names = names or {}
    label = lambda d, w: _own_name(names.get(d) or w)  # noqa: E731
    cat = category(event, r12, r56)
    rx = {"r12": _R12_NAME, "r56": _R56_NAME, **dict(CATEGORY_RULES)}.get(cat) or _event_names(event)
    if rx is None:
        return [(d, v, label(d, w)) for d, v, w in readings], True
    kept = [(d, v, label(d, w)) for d, v, w in readings if rx.search(label(d, w)) and not (cat == "r12" and d in rule41)]
    # A motion for leave, to expedite, or for oral argument decided beside the motion it concerns does not count for it.
    main = [x for x in kept if not _PROCEDURAL_NAME.search(x[2])] or kept
    listed = set()
    for phrase, name in re.findall(r"(motion\s+(?:to|for|in)\s+([a-z][a-z ]*?))(?=\s*(?:/|,|\(|$|\band\b))", (event or "").lower()):
        words = [w for w in name.split() if w not in ("partial", "the", "a", "an")]
        if words and rx.search(phrase) and not _PROCEDURAL_NAME.search(phrase) and words[0] != "miscellaneous":
            listed.add(words[0][:9])
    whole = all(any(re.search(r"\b" + re.escape(w), x[2], re.I) for x in main) for w in listed)
    return main, whole


_PROCEDURAL_NAME = re.compile(r"^\W*(?:[\w'’.-]+\s+){0,5}?motions?\s+(?:(?:for|to)\s+)?(?:leave|expedite|expedited|oral\s+argument)\b", re.I)


def _own_name(label: str) -> str:
    """A motion's own name, without the motion it concerns: "Motion to Defer Consideration of Plaintiff's Motion for
    Partial Summary Judgment" is a motion to defer, not a motion for summary judgment (2:24-cv-02339 doc 31). Names the
    report lists under one number ("Motion to Dismiss Case; Motion to Stay") are each kept."""
    return "; ".join(_one_name(x) for x in (label or "").split("; "))


def _one_name(label: str) -> str:
    first = _MOTION.search(label)
    if not first:
        return label
    second = _MOTION.search(label, first.end())
    return label[:second.start()] if second else label


def _event_names(event: str) -> re.Pattern | None:
    """The first word of each motion the event names ("compel", "remand", "summary"), for matching a motion's name."""
    words = []
    for name in re.findall(r"motion\s+(?:to|for|in)\s+([a-z][a-z ]*?)(?=\s*(?:/|,|\(|$|\band\b))", (event or "").lower()):
        parts = [w for w in name.split() if w not in ("partial", "the", "a", "an")]
        if parts and parts[0] not in ("miscellaneous", "leave"):
            words.append(re.escape(parts[0][:9]))
    return re.compile(r"\b(?:" + "|".join(dict.fromkeys(words)) + ")", re.I) if words else None


def rule41_only(readings: list[tuple[str, str, str]], names: dict | None, rule41: set, text: str = "",
                head: str = "") -> bool:
    """True when every motion to dismiss the ruling decides is a Rule 41 motion: the ruling is not a Rule 12 ruling. A
    ruling whose text numbers no motion to dismiss is read whole (rule41_text())."""
    dismiss = _dismiss_docs(readings, names)
    return all(d in rule41 for d in dismiss) if dismiss else rule41_text(text, head)


def read_ruling(text: str | None, event: str = "", r12: int = 0, r56: int = 0, source: str = "order", own_doc: str = "",
                motions: list[dict] | None = None, order_text: str | None = None) -> dict:
    """Everything this module reads from one ruling.

    outcome    the outcome the ruling is counted for: the outcomes of the motions principal() picks, combined (two motions
               decided differently are "mixed"), else classify()'s reading of the whole ruling, else ""
    readings   (docket number, outcome, words) for each motion a number names
    counted    the (docket number, outcome) pairs of the motions the ruling is counted for
    rule41     docket numbers of Rule 41 motions (voluntary dismissal, failure to prosecute) among the motions decided
    rule41_only  every motion to dismiss decided is a Rule 41 motion

    `motions` is the Written Opinions Report's list of motions the ruling decides ({"doc", "name"}); when given, only those
    numbers count and their names are used. `order_text` is the order's own text, read for Rule 41 motions when
    `text` is docket text."""
    names: dict[str, str] = {}
    for m in motions or []:
        if m.get("doc"):
            # One filing can carry two motions under one number ("21 Motion to Dismiss Case and ... 21 Motion to Stay").
            names[str(m["doc"])] = "; ".join(x for x in (names.get(str(m["doc"])), m.get("name", "")) if x)
    readings = per_motion(text, event, source, own_doc)
    order = order_text if source == "docket" else text
    vol = rule41_docs(order, readings, names, text if source == "docket" else "")
    head = re.sub(r"\s+", " ", _STAMP.sub(" ", unspace(order[:4000]))) if order else ""
    counted, whole = _counted(readings, event, r12, r56, names, vol) if readings else ([], False)
    counted = [(d, v) for d, v, _ in counted]
    outcome = combine([v for _, v in counted], len(counted) == 1) if counted and whole else ""
    whole_reading = classify(text, event, r12, r56, source)
    if outcome == "granted" and whole_reading == "granted_leave":
        outcome = whole_reading
    return {"outcome": outcome or whole_reading, "readings": readings, "counted": counted,
            "rule41": vol, "rule41_only": bool(r12) and rule41_only(readings, names, vol, text if source == "docket" else "", head)}


def motion_doc(text: str | None, event: str = "", r12: int = 0, r56: int = 0, source: str = "order", own_doc: str = "") -> str:
    """The docket number of the motion this ruling decides, read beside the motion's name, or ""."""
    if not text:
        return ""
    readings = per_motion(text, event, source, own_doc)
    picked = principal(readings, event, r12, r56) if readings else []
    return picked[0][0] if picked else ""


# ---------------------------------------------------------------- the motions a ruling decides, by name
_NAME = re.compile(r"\bmotions?\s+(?:to|for|in)\s+[A-Za-z]", re.I)
# Where a motion's name ends: its docket number or citation, a comma, the verb, or who filed it.
_NAME_END = re.compile(r"\s*[(,;:]|\s+(?:is|are|be|was|were|filed|brought|submitted|which|that|as|pursuant|under|or|and\s+(?:the\s+)?\d|"
                       r"R\.?\s*Docs?\.?|Rec\.?\s*Docs?\.?|ECF|Doc\.|is\s+hereby)\b|\s+\d|[.!?](?:\s|$)", re.I)
_RULED_AFTER = re.compile(r"[^;]{0,120}?\b(?:is|are|be|stands?)\s+(?:hereby\s+|herewith\s+|therefore\s+|accordingly\s+|also\s+)?"
                          r"(?:granted|denied|dismissed|moot|overruled|affirmed|stayed|continued|deferred)\b", re.I)


def motion_name(words: str) -> str:
    """The name of the motion in `words` ("Defendants' 7 12(b)(6) Motion to Dismiss is GRANTED" -> "Motion to Dismiss"),
    or "" when no motion is named."""
    m = _NAME.search(words or "")
    if not m:
        return ""
    rest = words[m.start():][:160]
    cut = _NAME_END.search(rest, len(m.group(0)))
    name = re.sub(r"\s+", " ", rest[:cut.start()] if cut else rest).strip()
    name = re.sub(r"^motions\b", "Motion", name, flags=re.I)
    name = _TITLE_VERB_JOINED.sub(r"\1 \2", name)       # "Order_Granting", joined by _prepared(), reads as written
    return name if len(name.split()) >= 3 else ""


def ruled_names(text: str | None, source: str = "docket", own_doc: str = "") -> list[str]:
    """The names of the motions a ruling decides, in the order it names them: each motion a docket number names beside a
    verdict, then each motion named just before its verdict ("the Motion to Remand is GRANTED"). A motion mentioned in
    passing ("Plaintiff is granted leave to file a motion for summary judgment") is not one."""
    if not text:
        return []
    names = [motion_name(w) for _, _, w in per_motion(text, "", source, own_doc)]
    prepared = _prepared(text, source)
    segs = _CLAUSE.split(prepared) if source == "docket" else (_segments(prepared, source) or _conclusion(prepared))
    for seg in segs:
        if not seg:
            continue
        for m in _MOTION.finditer(seg):
            name = motion_name(seg[m.start():])
            if not name:
                continue
            rest = seg[m.start() + len(name):]
            ruled = _RULED_AFTER.match(rest)
            if ruled and not _MOTION.search(rest[:ruled.end()]):
                names.append(name)
    out: list[str] = []
    for n in names:
        if n and not any(x.lower() == n.lower() for x in out):
            out.append(n)
    return out
