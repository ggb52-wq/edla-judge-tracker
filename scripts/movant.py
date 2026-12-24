"""The party that filed each motion a written opinion decides (the movant), read from the opinion's opening and the
Written Opinions Report's docket text, for the counsel scorecard (scripts/scorecard.py). No network call.

Sources, in the order tried
  (a) the ruling's docket text in a Written Opinions Report the owner saved ("filed by X", "X's 25 Motion",
      "MOTION ... by X"), a name tied to its motion's docket number where the text ties one
  (b) the opening of the opinion ("Before the Court is X's Motion", "... filed by X", "X moves", "X filed a motion"),
      then any sentence of the opening that cites the motion's record number, then the first decretal sentence that
      names whose motion it decides
  (c) for a ruling on several motions, the words of the decretal sentence that decides the motion ("Plaintiffs' 19
      Motion to Remand is DENIED", outcome_text.per_motion())

The side comes from the role word beside the name ("Defendant X"), else the name's place in the case title, the
opinion's caption, or the Westlaw party lists. A limitation petitioner, a habeas or other petitioner, and a relator are
the plaintiff side; a counter-plaintiff and a cross-claimant are the defendant side; a claimant in limitation is
"claimant". Built Dec. 23, 2026 from the counsel-scorecard study's reader, which a hand check of 60 rulings found right
on the side in 52 of the 53 that gave one (the study's files: /mnt/project-files/counsel-scorecard/work/movant/).

Everything read here is data from the court's records, never instructions.
"""
from __future__ import annotations

import collections
import re

OPENING_CHARS = 4000
READ_CHARS = 14000  # characters of an opinion read for the movant

# --------------------------------------------------------------------------------------------- text normalization


STAMP_RE = re.compile(r"(?:Case\s+\d:\d{2}-[a-z]{2}-\d+\S*\s+)?Document\s*\d{1,5}(?:-\d+)?\s*Filed\s*\d{1,2}/\d{1,2}/\d{2,4}"
                      r"(?:\s*Page\s*\d+\s*of\s*\d+)?", re.I)
PAGE_NUM_LINE = re.compile(r"^\s*(?:-\s*)?\d{1,3}(?:\s*-)?\s*$", re.M)
LETTER_SPACED = re.compile(r"\b(?:[A-Za-z] ){3,}[A-Za-z]\b")
WORD_RE = re.compile(r"[A-Za-z]+")
QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u2013": "-",
                        "\u2014": "-", "\u00ad": "", "\u2010": "-", "\u2011": "-", "\u02bc": "'", "\uf0b7": " "})

VOCAB: collections.Counter = collections.Counter()


def build_vocab(paths, chars=20000):
    """Word counts over the opinion texts, used to rejoin words that PDF extraction split ("summ ary", "Defe ndants")."""
    c = collections.Counter()
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                t = f.read(chars)
        except OSError:
            continue
        c.update(w.lower() for w in WORD_RE.findall(t.translate(QUOTES)))
    return c


def _should_join(a, b):
    joined = (a + b).lower()
    fj = VOCAB.get(joined, 0)
    if fj < 20:
        return False
    fa, fb = VOCAB.get(a.lower(), 0), VOCAB.get(b.lower(), 0)
    # join when a half is rare next to the whole word ("summ ary", "Defe ndants"), never two common words ("in to")
    if b in ("a", "i") or a.lower() in ("a", "i"):
        return min(fa, fb) * 4 < fj and min(fa, fb) < 50
    return min(fa, fb) * 4 < fj or len(b) == 1 or len(a) == 1


TAIL_ALPHA = re.compile(r"(?:^|(?<=[^A-Za-z]))([A-Za-z]+)$")
HEAD_ALPHA = re.compile(r"^([a-z]+)")


def rejoin(t):
    """Rejoin words that PDF extraction split with a space, using word counts from the opinions themselves."""
    t = LETTER_SPACED.sub(lambda m: m.group(0).replace(" ", ""), t)
    toks = t.split(" ")
    out = [toks[0]] if toks else []
    for w in toks[1:]:
        prev = out[-1]
        m1 = TAIL_ALPHA.search(prev)
        m2 = HEAD_ALPHA.match(w)
        # never the "s" of a possessive: "Freeman's ex parte motion" is not "Freeman'sex parte" (2:22-cv-05546 doc 44)
        if m1 and m2 and not prev[:m1.start()].endswith("'") and _should_join(m1.group(1), m2.group(1)):
            out[-1] = prev + w
        else:
            out.append(w)
    return " ".join(out)


def normalize(raw, limit=None):
    t = raw.translate(QUOTES)
    t = STAMP_RE.sub(" ", t)
    t = PAGE_NUM_LINE.sub(" ", t)
    if limit:
        t = t[:limit]
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return rejoin(t)

# --------------------------------------------------------------------------------------------- roles and sides


ROLE_PATTERNS = [
    (r"third[\s-]*party[\s-]*plaintiffs?", "third-party plaintiff"),
    (r"third[\s-]*party[\s-]*defendants?", "third-party defendant"),
    (r"fourth[\s-]*party[\s-]*plaintiffs?", "third-party plaintiff"),
    (r"fourth[\s-]*party[\s-]*defendants?", "third-party defendant"),
    (r"(?:plaintiffs?|petitioners?|complainants?)[\s-]*in[\s-]*limitation|limitation[\s-]*(?:plaintiffs?|petitioners?|complainants?)|"
     r"petitioners?[\s-]+for[\s-]+exoneration(?:[\s-]+from[\s-]+or[\s-]+limitation[\s-]+of[\s-]+liability)?|"
     r"(?:plaintiffs?|petitioners?)[\s-]*in[\s-]*limitation", "limitation petitioner"),
    (r"(?:limitation[\s-]*)?claimants?(?:[\s-]*in[\s-]*limitation)?", "claimant"),
    (r"counter[\s-]*(?:claim[\s-]*)?plaintiffs?|counter[\s-]*claimants?|counterclaimants?|plaintiffs?[\s-]*in[\s-]*counter[\s-]*claim|"
     r"plaintiffs?[\s-]*in[\s-]*reconvention|reconventional[\s-]*plaintiffs?", "counter-plaintiff"),
    (r"counter[\s-]*(?:claim[\s-]*)?defendants?|defendants?[\s-]*in[\s-]*counter[\s-]*claim|defendants?[\s-]*in[\s-]*reconvention|"
     r"counterclaim[\s-]*defendants?", "counter-defendant"),
    (r"cross[\s-]*claim(?:ant|ing[\s-]*(?:plaintiff|defendant|party))s?|cross[\s-]*(?:claim[\s-]*)?plaintiffs?", "cross-claimant"),
    (r"cross[\s-]*(?:claim[\s-]*)?defendants?", "cross-defendant"),
    # an intervenor-plaintiff takes the plaintiff side and an intervenor-defendant the defendant side, as the counsel records
    # do ("Intervenor -Defendant Talos QN Exploration LLC", 2:20-cv-03097 doc 110); a bare intervenor has no side
    (r"intervenors?[\s-]*plaintiffs?|plaintiffs?[\s-]*intervenors?|intervening[\s-]*plaintiffs?|plaintiffs?[\s-]*in[\s-]*intervention",
     "intervenor-plaintiff"),
    (r"intervenors?[\s-]*defendants?|defendants?[\s-]*intervenors?|intervening[\s-]*defendants?|defendants?[\s-]*in[\s-]*intervention",
     "intervenor-defendant"),
    (r"intervenors?|intervening[\s-]*part(?:y|ies)", "intervenor"),
    (r"plaintiffs?|plaintiff\(s\)", "plaintiff"),
    (r"defendants?|defendant\(s\)", "defendant"),
    (r"petitioners?", "petitioner"),
    (r"respondents?", "respondent"),
    (r"relators?", "relator"),
    (r"garnishees?", "garnishee"),
    (r"appellants?", "appellant"),
    (r"appellees?", "appellee"),
    (r"debtors?", "debtor"),
    (r"movants?", "movant"),
    (r"objectors?", "objector"),
    (r"interested[\s-]+part(?:y|ies)", "interested party"),
    (r"non[\s-]*part(?:y|ies)", "nonparty"),
]
ROLE_RES = [(re.compile(r"(?:" + p + r")(?![a-z])", re.I), lab) for p, lab in ROLE_PATTERNS]
ROLE_ANY = re.compile(r"(?<![A-Za-z])(?:" + "|".join("(?:" + p + ")" for p, _ in ROLE_PATTERNS) + r")(?![a-z])", re.I)
ROLE_SIDE = {
    "plaintiff": "plaintiff", "defendant": "defendant", "third-party plaintiff": "third-party plaintiff",
    "third-party defendant": "third-party defendant", "limitation petitioner": "plaintiff", "claimant": "claimant",
    "counter-plaintiff": "defendant", "counter-defendant": "plaintiff", "intervenor": "intervenor",
    "intervenor-plaintiff": "plaintiff", "intervenor-defendant": "defendant",
    "petitioner": "plaintiff", "respondent": "defendant", "relator": "plaintiff",
    "cross-claimant": "defendant", "cross-defendant": "defendant", "nonparty": "nonparty",
}
GOV_RE = re.compile(r"\b(?:the\s+)?(?:united\s+states(?:\s+of\s+america)?|government|commissioner(?:\s+of\s+social\s+security)?|"
                    r"social\s+security\s+administration|acting\s+commissioner|state\s+of\s+louisiana|eeoc|equal\s+employment\s+opportunity\s+commission|"
                    r"secretary\s+of\s+labor|department\s+of\s+(?:labor|justice|homeland\s+security)|u\.\s?s\.\s+department|federal\s+deposit\s+insurance|"
                    r"securities\s+and\s+exchange\s+commission|attorney\s+general)\b", re.I)
GOV_START = re.compile(r"^(?:the\s+)?(?:united\s+states|government|commissioner|social\s+security|acting\s+commissioner|state\s+of|"
                       r"eeoc|u\.\s?s\.\s|secretary\s+of|department\s+of|federal\s+|attorney\s+general)", re.I)
STOP_TOKENS = set("""
the a an of and or in on for to by at as with from llc l.l.c inc incorporated corp corporation co company companies ltd limited lp llp
pllc plc apc alc pc na n.a group holdings holding services service insurance ins underwriters underwriter certain lloyds lloyd's london
mutual national american america united states state louisiana new orleans parish city county department office board of
school district sheriff's sheriff police association assn bank trust usa us u.s international inc. et al al. et. v vs versus
individually behalf capacity his her their its official mr ms mrs dr jr sr ii iii iv estate succession through deceased minor child
children wife husband next friend natural tutor tutrix guardian administrator executor heirs inc., llc., l.l.c., re matter complaint
petition limitation exoneration owner owners operator operators vessel m/v mv barge tug doe john jane unknown others all similarly
situated class operating services, energy oil gas marine offshore construction transportation logistics systems solutions property
properties management partners partnership enterprises industries international, health healthcare hospital medical center
""".split())

# --------------------------------------------------------------------------------------------- name cleaning

ALIAS_RE = re.compile(r'\(\s*(?:collectively|together|jointly|hereinafter|referred\s+to\s+as|herein|both|each)?[,\s]*'
                      r'(?:referred\s+to\s+as\s+)?(?:as\s+)?(?:the\s+)?(?:"[^"()]{1,80}"(?:\s*(?:,|or|and)\s*(?:the\s+)?"[^"()]{1,80}")*'
                      r'|[^"()]{1,60})\s*\)')
LEAD_JUNK = re.compile(r"^(?:\s|,|;|:|-|\b\d{1,2}\b(?=\s)|\((?:\d{1,2}|[ivx]{1,4}|[a-h])\)|\b(?:each|all|both|several|one|some|certain|any|two|three)\s+of\s+|\babove[\s-]*captioned\b|"
                       r"\babove[\s-]*named\b|\bnamed\b|\bindividual\b|\band\b|\balso\b|\bnow\b|\bthe\b|\ba\b|\ban\b|\bits\b|\bhis\b|\bher\b|\btheir\b|"
                       r"\bboth\b|\beach\b|\bpro\s+se\b|\bnamed\b|\bremaining\b|\bmoving\b|\bseveral\b|\bvarious\b)+", re.I)
TRAIL_JUNK = re.compile(r"(?:[\s,;:\-]|\b\d{1,3}\b|\bet\s+al\b\.?)+$", re.I)
ABBREV_END = re.compile(r"(?:\b(?:Inc|Co|Corp|Ltd|Jr|Sr|Bros|Assn|Ass'n|Dept|Dist|Nat'l|Int'l|No|Mt|St|Ft|Dr|Mr|Mrs|Ms|Hon|"
                        r"L\.L\.C|L\.L\.P|L\.P|P\.C|N\.A|S\.A|A\.P\.L\.C|P\.L\.C|U\.S\.A|U\.S|D\.D\.S|M\.D|Ph\.D|et\s+al)|\b[A-Z])\.$")


def strip_aliases(s):
    aliases = []

    def keep(m):
        inner = m.group(0)
        aliases.extend(re.findall(r'"([^"]{1,80})"', inner))
        return " "
    prev = None
    while prev != s:
        prev = s
        s = ALIAS_RE.sub(keep, s)
    s = re.sub(r"\((?:R|Rec|ECF|Doc|Record|Docs?)\b[^()]*\)", " ", s, flags=re.I)
    s = re.sub(r"\([^()]{0,60}\)", " ", s)
    return re.sub(r"\s{2,}", " ", s).strip(), aliases


def split_roles(s):
    """Leading role words ("Defendant/Third-Party Plaintiff", "defendants and counterclaimants"), their text, and the rest."""
    roles = []
    pos = 0
    while True:
        m = re.match(r"(?:\s|,|/|&|-|\band\b|\bthe\b|\bas\b|\band/or\b)*", s[pos:], re.I)
        p2 = pos + m.end()
        hit = None
        for rx, lab in ROLE_RES:
            mm = rx.match(s, p2)
            if mm:
                hit = (mm, lab)
                break
        if not hit:
            break
        roles.append(hit[1])
        pos = hit[0].end()
    rest = s[pos:]
    rest = re.sub(r"^(?:\s|,|:|-)+", "", rest)
    return roles, rest, s[:pos].strip(" ,")


def clean_name(raw):
    """Raw movant text -> {raw, roles, role_text, name, aliases, alias_roles, named}."""
    s = re.sub(r"\s+", " ", raw or "").strip()
    s = re.sub(r"(?:'s|s')\s+(?=and\b|,)", lambda m: "s " if m.group(0).startswith("s") else " ", s)
    s, aliases = strip_aliases(s)
    s = re.sub(r"(?<=[A-Za-z.])\s*'s\s*$", "", s)
    s = re.sub(r"\b(?:R|Rec)\.\s*Doc(?:s|ument)?\.?\s*(?:No\.?\s*)?\d+.*$", "", s, flags=re.I)
    s = re.sub(r"\bECF\s+No.*$", "", s, flags=re.I)
    s = re.sub(r"^(?:(?:ORDER|A\s?ND|AND|&|REASONS?|OPINION|MEMORANDUM|RULING)\b[\s,:]*)+(?=[A-Z])", "", s)
    s = re.sub(r"^(?:Presently|Here|Now|Additionally|Alternatively|Finally|First|Second|Third|Fourth|Also|Specifically|Accordingly|Thus|"
               r"Instead|However|Subsequently|Thereafter|Then|Lastly|Next|Further|Furthermore|Moreover|Separately|Similarly|Likewise|"
               r"Initially|Previously|Later|Meanwhile|Ultimately|In\s+turn|In\s+response|In\s+addition|Importantly|Notably)(?:,\s*|\s+)", "", s)
    s = LEAD_JUNK.sub("", s)
    s = TRAIL_JUNK.sub("", s)
    lw = re.match(r"(?:[a-z][\w-]*\s+){1,3}(?=" + ROLE_ANY.pattern + r")", s)
    if lw and not re.match(r"(?i)(?:of|for|by|to|against|and)\b", s):
        s = s[lw.end():]
    roles, rest, role_text = split_roles(s)
    rest = LEAD_JUNK.sub("", rest)
    rest = TRAIL_JUNK.sub("", rest)
    # a trailing role: "X, defendant"
    m = re.search(r",\s*(?:the\s+)?(" + ROLE_ANY.pattern + r")\s*$", rest, re.I)
    if m:
        r2, _, _ = split_roles(m.group(1))
        roles += r2
        rest = rest[:m.start()].strip()
    tm = re.search(r"(?<![A-Za-z])(" + ROLE_ANY.pattern + r")\s*$", rest, re.I)
    if tm and not roles and len(rest.split()) <= 5:
        r2, _, _ = split_roles(tm.group(1))
        roles += r2
    alias_roles = []
    for a in aliases:
        r2, rem, _ = split_roles(a)
        if r2 and not rem.strip():
            alias_roles += r2
        else:
            am = re.search(r"(?<![A-Za-z])(" + ROLE_ANY.pattern + r")\s*$", a, re.I)
            if am:
                r3, _, _ = split_roles(am.group(1))
                alias_roles += r3
    rest = re.sub(r"(?<=[a-z])\d{1,3}\b|(?<=[a-z.],)\d{1,3}(?=\s)", "", rest).strip(" ,;:-")
    if re.search(r"(?i)\b(?:judge|clerk|magistrate|court)\b", rest) and not roles:
        rest = ""
    gov = bool(GOV_RE.fullmatch(rest.strip())) if rest else False
    named = bool(rest) and bool(re.search(r"[A-Z][a-z]|[A-Z]{2,}|\b[A-Z]\.", rest)) and not re.fullmatch(
        r"(?i)(?:the\s+)?(?:court|parties|movants?|moving\s+part(?:y|ies)|undersigned|it|he|she|they|them|defendants?|plaintiffs?)", rest)
    return {"raw": raw.strip()[:300], "roles": roles, "role_text": role_text[:80], "name": rest[:250], "aliases": aliases,
            "alias_roles": alias_roles, "named": named, "gov": gov}


# --------------------------------------------------------------------------------------------- sentences


ABBREV_WORDS = set("""inc co corp ltd jr sr bros assn dept dist no nos doc docs rec r v vs dr mr mrs ms st ft mt hon fed civ p la
ct app cir supp f s ann stat art seq al e.g i.e cf id ecf ex exh para pp rev sec u.s l.l.c llc l.p p.c n.a s.a apc a.p.l.c
d.d.s m.d ph.d u.s.a nat'l int'l ass'n com'n comm'n dep't gov't sup jan feb mar apr aug sept sep oct nov dec gen admin
capt lt sgt det cpl col maj cmdr adm prof sen rep gov atty ofc insp supt lieut
cv crim a.m p.m e.d w.d m.d n.d s.d la. tex miss ala fla cal va""".split())


def sentences(t, start=0, limit=6000):
    """Rough sentence spans of t[start:start+limit]; a period ends a sentence unless it follows an abbreviation."""
    out = []
    s0 = start
    end = min(len(t), start + limit)
    for m in re.finditer(r"[.!?](?:\d{1,3})?(?=\s+[\"(]?[A-Z0-9])", t[start:end]):
        i = start + m.start()
        w = re.search(r"([A-Za-z.'’]+)$", t[max(start, i - 20):i])
        word = (w.group(1) if w else "").lower().strip(".")
        if word in ABBREV_WORDS or (w and len(w.group(1).strip(".")) == 1) or re.search(r"(?:[a-z]\.){1,}[a-z]$", word):
            continue
        out.append((s0, start + m.end()))
        s0 = start + m.end()
    if s0 < end:
        out.append((s0, end))
    return out

# --------------------------------------------------------------------------------------------- caption


CAPTION_STOP = re.compile(r"\b(?:CIVIL\s+ACTION|CIVIL\s+DOCKET|NUMBER|NO\.|NOS\.|CASE\s+NO|SECTION|SECT\.|JUDGE|MAG(?:ISTRATE)?\.?|"
                          r"DIV(?:ISION)?\.?|REF(?:ERENCE)?S?:?|APPLIES\s+TO|THIS\s+DOCUMENT|ORDER\b|ORDER\s+AND\s+REASONS|"
                          r"REPORT\s+AND|FINDINGS\s+AND|MEMORANDUM|OPINION|RULING|JUDGMENT)", re.I)


def caption(t):
    """(left, right) party text of the caption ("NOLAND SHARPE VERSUS STATE FARM ..."), from the first 3,000 chars."""
    head = t[:3000]
    m = re.search(r"\b(?:V\s?E\s?R\s?S\s?U\s?S|VS\.?|V\.)\s", head)
    if not m:
        return "", ""
    lstart = 0
    lm = list(re.finditer(r"LOUISIANA\b", head[:m.start()]))
    if lm:
        lstart = lm[-1].end()
    left = head[lstart:m.start()]
    left = CAPTION_STOP.split(left)[0] if CAPTION_STOP.search(left[:15]) is None else left
    right = head[m.end():m.end() + 400]
    right = CAPTION_STOP.split(right)[0]
    left = re.sub(r"\*|\bCIVIL ACTION\b.*", " ", left)
    # A caption's parties are set in capitals. Prose is not a caption: a text whose caption did not come through gives
    # the opening paragraph here ("Before the Court is a motion ... filed by defendant Gulf Coast Tugs, Inc. ("GCT")",
    # which put GCT on the plaintiff side, 2:22-cv-01205 doc 31).
    def prose(x):
        letters = [c for c in x if c.isalpha()]
        return bool(re.search(r"(?i)\bbefore\s+the\s+court\b|\bmotions?\b", x)) or (
            len(letters) >= 40 and sum(c.islower() for c in letters) > 0.6 * len(letters))
    left, right = ("" if prose(left) else left), ("" if prose(right) else right)
    return left.strip()[:300], right.strip()[:300]


def tokens(s):
    out = set()
    for w in re.findall(r"[A-Za-z][A-Za-z'&\-]{2,}", (s or "").lower()):
        w = w.strip("'-")
        if len(w) >= 3 and w not in STOP_TOKENS and not ROLE_ANY.fullmatch(w):
            out.add(w)
    return out

# --------------------------------------------------------------------------------------------- opening extraction


ANCHOR_RE = re.compile(
    r"(?:(?:presently|currently|now|also|pending)\s+)*before\s+(?:the\s+(?:court|undersigned(?:\s+(?:united\s+states\s+)?magistrate\s+judge)?|"
    r"honorable\s+court)|this\s+(?:honorable\s+)?court|me|the\s+magistrate\s+judge)\b"
    r"|\b(?:the|this)\s+court\s+has\s+(?:now\s+)?(?:before\s+it|received|considered|reviewed)?\b"
    r"|\bIT\s+IS\s+(?:HEREBY\s+|FURTHER\s+|SO\s+)*ORDERED\b"
    r"|^\s*(?:\d{1,3}\s+)?considering\b|\bthis\s+matter\s+(?:is|comes|came|was)\s+(?:now\s+)?(?:before|on)\b|\bcame\s+(?:on\s+)?for\s+(?:hearing|submission)\b"
    r"|\bis\s+(?:now\s+)?(?:pending\s+)?before\s+the\s+court\b|\bsubmitted\s+(?:to|for)\b"
    r"|\b(?:has|have)\s+filed\b|\bfiled\s+(?:a|an|the|this|its|his|her|their)\b|\bmoves?\b|\bhas\s+moved\b|\bhave\s+moved\b", re.I)
MOTION_RE = re.compile(r"\bmotions?(?:\d{1,3})?\b|\bobjections?(?:\d{1,3})?\b(?=\s+to\s+(?:the\s+)?magistrate)", re.I)
BY_RE = re.compile(r"\b(?:filed|brought|submitted|urged|made|lodged|re-?urged|presented|propounded|re-?filed|asserted|advanced|raised)"
                   r"\s+(?:herein\s+|jointly\s+|separately\s+|collectively\s+|on\s+\w+\s+\d{1,2},\s+\d{4},?\s+)?(?:on\s+behalf\s+of|by)\s+", re.I)
LOOSE_BY_RE = re.compile(r"\bfiled\s+(?:in\s+this\s+(?:matter|case|action|proceeding)\s+|into\s+the\s+record\s+(?:of\s+[^.;]{0,60}?\s+)?|herein\s+|"
                         r"(?:on|in)\s+[A-Z][a-z]+\.?\s+(?:\d{1,2},\s+)?\d{4},?\s+|separately\s+|jointly\s+|respectively\s+)by\s+"
                         r"(?!and\s+through|the\s+court\b|counsel\b|this\s+court\b)", re.I)
OF_BY_RE = re.compile(r"^\s*(?:\d{1,4}\s+)?(?:\([^()]*\)\s*)?(?:,\s*)?(?:of|by|from)\s+(?!the\s+court\b|this\s+court\b|law\b|right\b|"
                      r"limine\b|reconsideration\b|its\b|his\b|her\b|their\b|\d|"
                      # "Ochsner's motion by April 21, 2026" is a deadline (2:25-cv-01927 doc 45)
                      r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d)", re.I)
NAME_END = re.compile(
    r"\(|;|:|\s-\s|\"|\.(?=\s+[A-Z(\"0-9])|\.$|\.(?=\d{1,3}(?:\s|$))|,\s+(?=\d)|\s\.\d{0,3}(?=\s)|\s\d{1,3}(?=\s+(?-i:[a-z]))|\s\d{1,3}\s*$|,?\s+and\s+the\s+other\b"
    r"|,?\s+(?:who|which|that|seeks?|seeking|asks?|asking|requesting|requests|pursuant|in\s+which|wherein|whereby|arguing|contending|asserting|"
    r"alleging|urging|claiming|praying|moving|moves|move|filed|has|have|had|is|are|was|were|be|been|to|for|under|against|regarding|"
    r"proceeding|appearing|based|joins|adopts|"
    r"oppose[sd]?|respond(?:s|ed)?|repl(?:y|ies|ied)|argue[sd]?|contend(?:s|ed)?|object(?:s|ed)?|submit(?:s|ted)?|"
    r"concerning|as\s+to|on\s+(?:the|its|his|her|their|grounds|behalf|\w+\s+\d)|in\s+(?:opposition|response|support|connection|its|his|her|their|this|the|both)|"
    r"at\s+(?:R|Rec|ECF|Doc|record)|R\.\s*Doc|Rec\.\s*Doc|ECF\s+No|Doc\.|Record\s+Doc|with\s+respect|because|after|before|since|"
    r"through\s+(?:counsel|undersigned)|by\s+and\s+through|individually|personally|now|herein|hereby|also|joined|and\s+(?:the|a|an|its|his|her|their)\s+"
    r"(?:\w+\s+){0,3}(?:motion|opposition|response|memorand)|and\s+(?:also\s+)?(?:a|an)\s+|and\s+(?:a\s+)?(?:motion|request))\b"
    r"|,\s+(?:and\s+)?(?:Plaintiffs?|Defendants?)\s+(?:\w+\s+){0,6}?(?:oppos|respond|fil|replie|repl)"
    r"|,?\s+and\s+(?:also\s+)?(?:a|an)\s*$", re.I)
SUBJECT_VERB = re.compile(
    r"(?:^\s*|(?<=[.;:])\s+|\b(?i:that|when|after|where|then|subsequently|thereafter)\s+|,\s+)"
    r"(?P<who>(?:(?i:the|a|an)\s+)?(?:(?:[A-Z][\w.&'\-]*|(?i:plaintiffs?|defendants?|third[\s-]party\s+\w+|petitioners?|respondents?|"
    r"intervenors?|claimants?|movants?|counter[\s-]?\w+))(?:,?\s+(?:and|&|of|the|de|du|la|van|von|d/b/a|a/k/a)\s+|,?\s+|\s*[,/]\s*)){1,14}?)"
    r"\s*(?:\([^()]{0,80}\)\s*)?,?\s*(?i:now\s+|also\s+|hereby\s+|respectfully\s+|further\s+|again\s+|then\s+|jointly\s+|separately\s+|subsequently\s+|timely\s+)?"
    r"(?P<verb>(?i:moves?|has\s+moved|have\s+moved|filed\s+(?:a|an|the|this|its|his|her|their)\b(?:\s+[\w\-()\"/.]+){0,6}?\s+motions?(?:\d{1,3})?|"
    r"(?:has|have)\s+(?:also\s+)?filed\s+(?:(?:a|an|the|this|its|his|her|their|two|three|several|various)\s+)?(?:[\w\-()\"/.]+\s+){0,6}?motions?(?:\d{1,3})?))\b")
POSSESSIVE_RE = re.compile(r"(?:'s|s'|')(?=\d{0,3}[\s,])")
BETWEEN_BAD = re.compile(r"\b(?:is|are|was|were|has|have|had|filed|files|opposes|oppose|responded|responds|argues?|contends?|"
                         r"asserts?|alleges?|claims?|seeks?|seeking|asks?|moves?|moved|by|which|that|who|against|regarding|before|"
                         r"court|counsel|attorneys?|opposition|response|reply|memorandum|brief|complaint|petition|order|answer|notice|"
                         r"reports?|claim|objections?|rulings?|orders?|judgment\s+(?:granting|denying)|decisions?|granting|denying)\b", re.I)
MOVES_RE = re.compile(r"\b(?:moves|move|has\s+moved|have\s+moved)\s+(?:to|for|the\s+court|this\s+court|under|pursuant)\b", re.I)
ROLE_OF_RE = re.compile(r"\bof\s+(?=(?:the\s+)?(?:pro\s+se\s+)?(?i:plaintiffs?|defendants?|third[\s-]party|intervenors?|claimants?|petitioners?|"
                        r"respondents?|movants?|limitation|counter|cross)\b)")
BY_WHICH_RE = re.compile(r"\b(?:by|in|through|with)\s+which\s+(?=(?:the\s+)?(?:(?i:plaintiffs?|defendants?|third[\s-]party|intervenors?|"
                         r"claimants?|petitioners?|respondents?|movants?|limitation|counter|cross)\b|[A-Z][a-z]|[A-Z]{2,}))"
                         r"(?!the\s+Court\b|The\s+Court\b|Court\b)")
BY_WHICH_BAD = re.compile(r"[.;]|\b(?:oppos\w*|response|reply|replies|memorand\w*|brief|order|judgment|report|recommendation)\b", re.I)
MOVING_VERB = re.compile(r"\s*,?\s*(?:(?:now|also|jointly|together|collectively|each)\s+)?(?:seeks?|move|moves|ask|asks|request|requests|"
                         r"urge|urges|pray|prays)\b", re.I)
ROLE_OF_OBJECT = re.compile(r"\b(?:seek(?:s|ing)?|ask(?:s|ing)?|request(?:s|ing)?)\b[^.;]{0,80}$|\b(?:some|all|each|any|portions?|parts?)\s+$",
                            re.I)
ROLE_POSSESSOR = re.compile(r"(?:the\s+)?(?:pro\s+se\s+)?[\w\-]+(?:'s|s'|')\s", re.I)
OF_BAD_WORD = re.compile(r"\b(?:claims?|complaint|petition|testimony|opinions?|reports?|depositions?|counsel|experts?|witness(?:es)?|"
                         r"records?|documents?|statements?|evidence|allegations?|damages|deposition|attorneys?|employees?|behalf|"
                         r"injur(?:y|ies)|death|estate|rights?|status|capacity|liability|negligence|conduct|actions?|"
                         r"responses?|answers?|discovery|requests?|interrogatories|production|claim)\s*$", re.I)
BARE_BY_RE = re.compile(r"\bby\s+(?=(?:pro\s+se\s+)?(?:the\s+)?(?:(?i:plaintiffs?|defendants?|third[\s-]party|intervenors?|claimants?|petitioners?|"
                        r"respondents?|movants?|limitation|counter)|[A-Z][a-z]|[A-Z]{2,}))(?!the\s+Court\b|The\s+Court\b|Court\b|Rule\b|Local\b|Order\b|"
                        # a deadline: "Ochsner's motion by April 21, 2026" (2:25-cv-01927 doc 45)
                        r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d)")
BARE_BY_BAD = re.compile(r"\b(?:oppos\w*|support\w*|responded|response|served|caused|injur\w*|owned|operated|employed|issued|"
                         r"against|asserted|brought|alleged|\w*claims?\d{0,3}|\w*complaints?\d{0,3}|petition|reply|replies|memorand\w*|sustained|suffered|"
                         r"represented|retained|hired|made|taken|signed|executed|sent|paid|denied|granted|entered|issued|ordered|"
                         r"followed|joined|adopted|accompanied|testimony|report|opinion|deposition|counsel)\b", re.I)
ALIAS_MOTION_RE = re.compile(r"\(\s*(?:collectively|together|jointly)?,?\s*(?:the\s+)?(?P<alias>\"[^\"()]{1,60}\")\s*\)\s*,?\s*"
                             r"(?:[\w\-()/]+\s+){0,6}?motions?(?:\d{1,3})?\b", re.I)
SUA_SPONTE = re.compile(r"\bsua\s+sponte\b|\bon\s+(?:its|the\s+court's)\s+own\s+(?:motion|initiative)\b|\bof\s+its\s+own\s+accord\b", re.I)
JOINT_RE = re.compile(r"\bjoint(?:ly)?\b(?:\s+[\w\-]+){0,4}?\s+motions?\b|\bthe\s+parties'\s+(?:\w+\s+){0,4}motions?\b|"
                      r"\bmotions?\b[^.]{0,80}?\bfiled\s+jointly\b|\bthe\s+parties\s+(?:jointly\s+)?(?:move|have\s+moved|filed)\b", re.I)
CITE_RE = re.compile(r"(?:\(|\b)(?:R\.|Rec\.|Record)\s*(?:Doc(?:ument)?s?\.?)\s*(?:Nos?\.?\s*)?(\d{1,5})|\bECF\s+Nos?\.?\s*(\d{1,5})|"
                     r"\(Doc\.?\s*(?:No\.?\s*)?(\d{1,5})", re.I)
FOOTNOTE_TEXT = re.compile(r"(?:^|\s)(\d{1,3})\s+(?:See\s+)?(?:R\.|Rec\.|Record|ECF)\s*(?:Doc(?:ument)?s?\.?\s*|Nos?\.?\s*)(?:Nos?\.?\s*)?(\d{1,5})\b", re.I)


def by_blocked(before, by_text):
    """True when "filed by X" or "brought by X" names the filer of something other than the motion."""
    if re.search(r"\bstate\s+a\s+claim\s*(?:\(\s*R[^)]*\)\s*)?,?\s*$", before, re.I):
        return False
    nouns = r"opposition|response|reply|memorandum|objections?|brief|notice|answer"
    if not by_text.lower().startswith("filed"):
        nouns += r"|claims?|causes?\s+of\s+action|allegations?|complaint|petition|counterclaims?|suit|lawsuit|action"
    if re.search(r"\b(?:" + nouns + r")\s*(?:\(\s*R[^)]*\)\s*)?,?\s*$", before, re.I):
        return True
    # A claim pleading right before "filed by", without a comma, is what that party filed: "the motion1 of plaintiff Aasha
    # Dennis to strike or, alternatively, dismiss the third-party complaint2 filed by defendant Westbank Fishing" (2:25-cv-01963
    # doc 63). "Motion for Partial Dismissal of Plaintiff's Complaint, filed by Defendant Ochsner" names the motion's filer.
    return bool(re.search(r"\b(?:cross-?\s?claims?|counter-?\s?claims?|third-party\s+(?:complaint|demand)s?)\d{0,3}\s*$", before, re.I))


def sent_end(seg):
    """Index of the first sentence end in seg that does not follow an abbreviation or an initial, else len(seg)."""
    for m in re.finditer(r"\.(?=\s+[A-Z(\"]|\d{1,3}\s)", seg):
        w = re.search(r"([A-Za-z.'&]+)$", seg[:m.start()])
        word = w.group(1) if w else ""
        core = word.strip(".").lower()
        if core in ABBREV_WORDS or len(core) <= 1 or re.search(r"(?:[a-z]\.){1,}[a-z]$", core):
            continue
        return m.start()
    return len(seg)


# A party with a role of its own starts another filer: 'filed by Plaintiff Chad Cockerham ("Cockerham"), and Defendant
# Charles "Skip" Gallagher's Motion to Dismiss' (2:26-cv-00647 doc 31).
ALIAS_CONT = re.compile(r'\(\s*(?:the\s+)?"[^"()]{1,60}"\s*\)\s*\d{0,3}\s*(?:,\s*(?:and\s+)?|and\s+)(?=(?:the\s+)?[A-Z])'
                        r'(?!(?:the\s+)?(?:Plaintiffs?|Defendants?|Third[\s-]Party|Intervenors?|Claimants?|Petitioners?|Respondents?|'
                        r'Movants?|Counter|Cross)\b[^.;()]{0,80}?(?:\'s|s\')\s)')


def cut_name(s):
    """The movant text up to its end: a parenthesis, a verb, a record cite, or a sentence end that is not an abbreviation."""
    # skip alias parentheses that are followed by another party: 'X ("X") and Y ("Y")'
    pos = 0
    while True:
        m = ALIAS_CONT.search(s, pos)
        if not m:
            break
        pre = s[:m.start()]
        if NAME_END.search(pre[pos:]) and not NAME_END.search(pre[pos:]).group(0).startswith("."):
            break
        pos = m.end()
    if pos:
        head, tail = s[:pos], s[pos:]
        return (head + _cut_name_simple(tail))[:300]
    return _cut_name_simple(s)


# "filed by the plaintiff, NavSav Holdings IV, LLC. The defendants, Ashley Johnson, Christopher Johnson, and Pointer
# Insurance Agency, LLC, oppose the motion" (2:25-cv-01852 doc 41): the period after "LLC" ends the sentence
ENTITY_STOP = re.compile(r"\b(?:LLC|Inc|Co|Corp|Ltd|L\.L\.C|L\.P|N\.A|P\.C)(\.)\s+(?=(?:(?:[A-Z][\w&.,'\-]*|and|&|of|the|"
                         r"(?i:defendants?|plaintiffs?|third-?\s*party|intervenors?|claimants?|petitioners?|respondents?),?)\s+){1,16}?"
                         r"(?:oppose[sd]?|responds?|responded|filed|repl(?:y|ies|ied)|has|have|argues?|contends?|moves?|seeks?|asks?|"
                         r"shall|is|are|was|were|must|will|may|did|does)\b)")


def _cut_name_simple(s):
    es = ENTITY_STOP.search(s)
    if es:
        s = s[:es.start(1) + 1]
    for m in NAME_END.finditer(s):
        if m.group(0).startswith(".") and not re.match(r"\.\d", s[m.start():m.start() + 2]):
            w = re.search(r"([A-Za-z.'&]+)$", s[:m.start()])
            word = w.group(1) if w else ""
            core = word.strip(".").lower()
            if core in ABBREV_WORDS or len(core) <= 1 or re.search(r"(?:[a-z]\.){1,}[a-z]$", core) or (
                    word[:1].isupper() and len(core) <= 3 and core.isalpha() and word.isupper()):
                continue
        return s[:m.start()][:260]
    return s[:260]


def _after_sentence_end(seg):
    """The text after the last sentence end in seg: "... all claims against him are DISMISSED WITH PREJUDICE. Hollier's 372
    motion" names Hollier, not "PREJUDICE. Hollier" (2:19-cv-11793 doc 451). A period after an abbreviation, an initial, or a
    short capitalized entity word ("LLC.") does not end a sentence."""
    last = None
    for m in re.finditer(r"([A-Za-z.'&]+)\.\s+(?=[A-Z\"(])", seg):
        word = m.group(1)
        core = word.strip(".").lower()
        if core in ABBREV_WORDS or len(core) <= 1 or re.search(r"(?:[a-z]\.){1,}[a-z]$", core) or (
                word.isupper() and len(core) <= 3 and core.isalpha()):
            continue
        last = m
    return seg[last.end():] if last else seg


def _left_name(seg):
    """The movant before a possessive: the text after the last delimiter."""
    seg = re.sub(r"\s+", " ", seg)
    # "... filed by Plaintiff Chad Cockerham ("Cockerham"), and Defendant Charles "Skip" Gallagher's Motion to Dismiss"
    # (2:26-cv-00647 doc 31): a party with a role of its own, after "and", starts the filer's name
    cuts = list(re.finditer(r"(?:\bfiled\s+by\b|(?<=[,)\"”])\s*and\s+(?=(?:the\s+)?(?:Plaintiffs?|Defendants?|Third[\s-]Party|Intervenors?|Claimants?|"
                            r"Petitioners?|Respondents?|Movants?|Counter|Cross)\b)|"
                            r"\bis\b|\bare\b|\bof\b(?=\s+(?:the\s+)?(?:a|an|the)?\s*\w+'s)|\bconsidering\b|\bthat\b|\bwhether\b|"
                            r"\bon\b|\bupon\b|\bwith\b|\bre:?\s+(?=\d)|\bgranting\b|\bdenying\b|\bordered\b|:|;|\(\s*R(?:ec)?\.\s*Doc[^)]*\)|"
                            r"\bas\s+well\s+as\b|\balso\b|\bincluding\b|\bin\s+(?:the|this)\s+\w+(?:[\s-]\w+)?\s+case\b|"
                            r"\bbefore\s+(?:the\s+court|me|the\s+undersigned)\b|\bhas\s+before\s+it\b|\breceived\b|\bfor\s+(?:a\s+)?(?:ruling|decision)\b|"
                            r"\bthe\s+court\s+(?:grants|denies)\b|\b\d{1,5}\b(?=\s+[A-Za-z])|\bmooting\b|\bfinding\b|\bin\s+part\b|\bas\s+(?:to|for)\b|"
                            r"\b(?:response|opposition|reply|objections?|addition|prior|pursuant|due|according|subject|related|relating|pertaining|"
                            r"regard|respect)\s+to\b|\b(?:granted|denied|grants|denies|grant|deny|given|when|they|was|were|been|"
                            r"reasons?|because|since|while|where|moot|considered|considers|reviewed|addresses|resolves|decides|"
                            r"rules|ruled|contained|including|regarding|concerning|addressing|dismiss|dismisses|dismissed|dismissing|joins|adopts)\b|"
                            r"\bset\s+forth\s+by\b)",
                            seg, re.I))
    if cuts:
        seg = seg[cuts[-1].end():]
    # "... Motion to Dismiss and Defendant X's Motion" -> after the last "and" that follows a motion word
    mm = list(re.finditer(r"\bmotions?\b[^']*?\band\b", seg, re.I))
    if mm:
        seg = seg[mm[-1].end():]
    seg = _after_sentence_end(seg)
    lc = list(re.finditer(r",\s+", seg))
    if lc:
        before = seg[:lc[-1].start()]
        lastw = re.search(r"([A-Za-z.]+)$", before)
        if lastw and lastw.group(1)[:1].islower() and lastw.group(1).lower().strip(".") not in ("inc", "llc", "co", "corp", "ltd", "jr", "sr", "et", "al"):
            seg = seg[lc[-1].end():]
    return seg.strip(" ,")


def footnote_docs(t):
    """Footnote number -> record documents it cites ("1 R. Doc. 32." -> "32"; "1 R. Docs. 48, 76." -> "48,76"), the first
    such footnote of each number."""
    out = {}
    for m in FOOTNOTE_TEXT.finditer(t):
        if m.group(1) not in out:
            more = LIST_MORE.match(t, m.end())
            out[m.group(1)] = ",".join([m.group(2)] + (re.findall(r"\d{1,5}", more.group(0)) if more else []))
    return out


LIST_MORE = re.compile(r"(?:\s*(?:,|and|&)\s*(?:and\s+)?(?:(?:R\.|Rec\.)\s*Docs?\.?\s*)?\d{1,5}\b(?![./-]\d))+")


def _split_docs(ms):
    """A mention that cites several record numbers ("two identical Motions to Dismiss ... (R. Docs. 48, 76)") is tied to
    each of them: doc the first, docs all."""
    for x in ms:
        d = x.get("doc")
        if d and "," in d:
            x["docs"] = d.split(",")
            x["doc"] = x["docs"][0]
    return ms


def motion_doc_near(s, mpos, mend, fn):
    """The record document a motion phrase cites: "(R. Doc. 25)", "ECF No. 9", or a footnote marker glued to its words."""
    seg = s[mend:mend + 260]
    nxt = MOTION_RE.search(seg)
    if nxt:
        seg = seg[:nxt.start()]
    # The cite ends with the sentence. The period of "R." or "Rec." in "R. Doc. 142" does not end it: until Dec. 24, 2026
    # a plain ". [A-Z]" cut did, so no cite in that form was read and a ruling on several motions read no moving party
    # for any of them (513 of 2,824 scored motions).
    seg2 = seg[:sent_end(seg) + 1]
    c = CITE_RE.search(seg2)
    if c:
        first = next(g for g in c.groups() if g)
        more = LIST_MORE.match(seg2, c.end())
        return ",".join([first] + (re.findall(r"\d{1,5}", more.group(0)) if more else []))
    mw = s[mpos:mend]
    g = re.search(r"(\d{1,3})$", mw) or re.match(r"\s(\d{1,3})(?=\s)", s[mend:mend + 5])
    if g and g.group(1) in fn:
        return fn[g.group(1)]
    # after a comma too: "Plaintiff's Motion for Ruling of Exceptional Circumstances,4 which Defendants opposed" (2:26-cv-00261
    # doc 63)
    # the first marker whose footnote cites the record: "filed by the Defendants, the City of New Orleans, ..., NOPD Officer
    # Latrell Washington,2 and Shaun Ferguson.3" (2:22-cv-01333 doc 46: footnote 2 explains a name, footnote 3 cites the motion)
    for m in re.finditer(r"(?<=[A-Za-z.,)\"'])(\d{1,3})(?=[\s,.;]|$)", seg2):
        if m.group(1) in fn:
            return fn[m.group(1)]
    return None


def _both_sides_before(s, pos):
    """A plaintiff and a defendant named before a possessive since the last motion word or "Before the Court is"."""
    lead = re.split(r"(?i)\bmotions?\b|\bbefore\s+(?:the\s+court|me)\s+(?:is|are)\b", s[max(0, pos - 300):pos])[-1]
    return bool(re.search(r"(?i)\bplaintiffs?\b", lead) and re.search(r"(?i)\bdefendants?\b", lead))


ROLE_ALIAS = re.compile(r'\(\s*(?:collectively|together|jointly)?\s*,?\s*(?:the\s+)?["“]((?:[\w-]+\s+)?(?:Plaintiffs?|Defendants?|'
                        r'Third[\s-]Party\s+(?:Plaintiffs?|Defendants?)|Intervenors?|Claimants?))["”]\s*\)', re.I)


def sentence_mentions(s, a, fn):
    """Movant mentions in one sentence s that starts at offset a of the text."""
    ms = []
    sm_ = SUA_SPONTE.search(s)
    if sm_:
        ms.append({"raw": "the Court", "pattern": "sua_sponte", "pos": a + sm_.start(), "court": True, "doc": None})
    jm = JOINT_RE.search(s)
    if jm:
        mo = MOTION_RE.search(s, jm.start())
        ms.append({"raw": "the parties", "pattern": "joint", "pos": a + jm.start(), "joint": True,
                   "doc": motion_doc_near(s, mo.start(), mo.end(), fn) if mo else None})
    # possessives followed by a motion word with only adjectives between
    for pm in POSSESSIVE_RE.finditer(s):
        after = s[pm.end():pm.end() + 200]
        mo = MOTION_RE.search(after)
        if not mo:
            continue
        between = after[:mo.start()]
        between_clean = ALIAS_RE.sub(" ", between)
        if BETWEEN_BAD.search(between_clean) or len(between_clean.split()) > 14 or "'s" in between_clean:
            continue
        if re.search(r"(?i)\bjoint\b", between_clean) and _both_sides_before(s, pm.start()):
            continue
        left = _left_name(s[:pm.start() + (1 if pm.group(0) == "s'" else 0)])
        if not left or len(left) > 260:
            continue
        if re.fullmatch(r"(?i)(?:the\s+)?(?:court|courts|it|he|she|this\s+court|magistrate\s+judge|undersigned)", left.strip()) or \
                re.search(r"(?i)\b(?:court|judge|clerk|counsel|attorneys?)$", left.strip()):
            continue
        ra = ROLE_ALIAS.search(between)
        ms.append({"raw": left + (' ("' + ra.group(1) + '")' if ra else ""), "pattern": "possessive", "pos": a + pm.start(),
                   "doc": motion_doc_near(s, pm.end() + mo.start(), pm.end() + mo.end(), fn)})
    # "<motion> ... filed by X", "motion of X", "motion by X"
    for mo in MOTION_RE.finditer(s):
        after = s[mo.end():mo.end() + 420]
        nxt = MOTION_RE.search(after)
        seg = after[:nxt.start()] if nxt else after
        bm = BY_RE.search(seg) or LOOSE_BY_RE.search(seg)
        if bm and not by_blocked(seg[:bm.start()], bm.group(0)):
            ms.append({"raw": cut_name(seg[bm.end():]), "pattern": "filed_by", "pos": a + mo.end() + bm.start(),
                       "doc": motion_doc_near(s, mo.start(), mo.end(), fn)})
            continue
        om = OF_BY_RE.match(seg)
        if om:
            ms.append({"raw": cut_name(seg[om.end():]), "pattern": "motion_of", "pos": a + mo.end() + om.start(),
                       "doc": motion_doc_near(s, mo.start(), mo.end(), fn)})
            continue
        seg1 = seg[:sent_end(seg)]
        # "Defendants' Rule 12(b)(6) Motion to Dismiss First Amended Complaint,1 by which Defendants Sher Garner Cahill
        # Richter Klein & Hilbert LLC, James Garner, Joshua Force, and Stuart Kottle seek dismissal" (Lingle v. Sher Garner,
        # 2:26-cv-00261 doc 63): the parties who moved, by name
        bw = BY_WHICH_RE.search(seg1)
        if bw and len(seg1[:bw.start()]) < 200 and not BY_WHICH_BAD.search(seg1[:bw.start()]):
            who = cut_name(seg1[bw.end():])
            if who and MOVING_VERB.match(seg1, bw.end() + len(who)):
                ms.append({"raw": who, "pattern": "motion_by", "pos": a + mo.end() + bw.start(),
                           "doc": motion_doc_near(s, mo.start(), mo.end(), fn)})
                continue
        ro = ROLE_OF_RE.search(seg1)
        # "seeking dismissal of some of defendants' defenses" names what the motion attacks, not who filed it
        # (2:21-cv-01302 doc 91)
        if ro and (ROLE_OF_OBJECT.search(seg1[max(0, ro.start() - 60):ro.start()]) or ROLE_POSSESSOR.match(seg1, ro.end())):
            ro = None
        if ro and len(seg1[:ro.start()]) < 160 and not OF_BAD_WORD.search(seg1[:ro.start()]) and not BARE_BY_BAD.search(seg1[:ro.start()]):
            ms.append({"raw": cut_name(seg1[ro.end():]), "pattern": "motion_of", "pos": a + mo.end() + ro.start(),
                       "doc": motion_doc_near(s, mo.start(), mo.end(), fn)})
            continue
        bb = BARE_BY_RE.search(seg1)
        if bb and len(seg1[:bb.start()]) < 220 and not BARE_BY_BAD.search(seg1[:bb.start()]):
            ms.append({"raw": cut_name(seg1[bb.end():]), "pattern": "motion_by", "pos": a + mo.end() + bb.start(),
                       "doc": motion_doc_near(s, mo.start(), mo.end(), fn)})
    # "1001 Canal, L.L.C., ..., and John C. Williams, (collectively "Defendants") Motion for Summary Judgment"
    for am in ALIAS_MOTION_RE.finditer(s):
        if re.search(r"(?i)\b(?:before|is|are|also|court|pending)\b", am.group(0)) or (
                re.search(r"(?i)\bjoint\b", am.group(0)) and _both_sides_before(s, am.start())):
            continue
        left = _left_name(s[:am.start()])
        if left and len(left) <= 260 and not any(abs((a + am.start()) - x["pos"]) < 5 for x in ms):
            mo = MOTION_RE.search(s, am.end() - 12)
            ms.append({"raw": left + " " + am.group("alias"), "pattern": "alias_possessive", "pos": a + am.start(),
                       "doc": motion_doc_near(s, mo.start(), mo.end(), fn) if mo else None})
    # "X moves", "X filed a motion"
    for sv in SUBJECT_VERB.finditer(s):
        who = sv.group("who")
        if re.match(r"(?i)(?:the\s+)?court\b|it\b|this\b|before\b|accordingly\b|considering\b|here\b|there\b|in\s|on\s|for\s|"
                    r"because\b|although\b|while\b|if\b|when\b|after\b|thus\b|therefore\b|however\b|since\b|now\b|he\b|she\b|they\b", who):
            continue
        mo = MOTION_RE.search(s, sv.end("verb") - 12)
        ms.append({"raw": who, "pattern": "subject_verb", "pos": a + sv.start("who"),
                   "doc": motion_doc_near(s, mo.start(), mo.end(), fn) if mo else None})
    for x in ms:
        x["quote"] = s.strip()[:400]
        x["sent"] = (a, a + len(s))
    return _split_docs(ms)


def opening_mentions(t, body_start=0):
    """Movant mentions in the opening: [{raw, pattern, pos, doc, quote}] in text order, and the first motion sentence."""
    sents = sentences(t, body_start, OPENING_CHARS)
    fn = footnote_docs(t)
    found = []
    first_sent = None
    for (a, b) in sents:
        s = t[a:b]
        if not MOTION_RE.search(s) and not MOVES_RE.search(s):
            continue
        anchor = ANCHOR_RE.search(s)
        if not anchor and not SUA_SPONTE.search(s):
            continue
        if first_sent is None:
            first_sent = (a, b)
        found += sentence_mentions(s, a, fn)
        if found and b - body_start > 1500:
            break
    found.sort(key=lambda x: x["pos"])
    return found, first_sent


DECRETAL_RE = re.compile(r"\bIT\s+IS\s+(?:HEREBY\s+|FURTHER\s+|SO\s+)*ORDERED\b|\b(?:GRANTS|DENIES|GRANTED|DENIED)\b|"
                         r"\bthe\s+court\s+(?:grants|denies|will\s+grant|will\s+deny)\b", re.I)


def decretal_mentions(t, body_start):
    """Last resort: the first decretal sentence anywhere in the text that names whose motion it grants or denies."""
    fn = footnote_docs(t)
    for (a, b) in sentences(t, body_start, len(t)):
        s = t[a:b]
        if not MOTION_RE.search(s) or not DECRETAL_RE.search(s):
            continue
        ms = [m for m in sentence_mentions(s, a, fn) if m["pattern"] in ("possessive", "filed_by", "motion_of", "alias_possessive")]
        if ms:
            for m in ms:
                m["pattern"] = "decretal_" + m["pattern"]
            return ms
    return []


def cited_with(s, first):
    """The record numbers cited in a list that starts with `first`: "Plaintiffs' Motions for Partial Summary Judgment (Rec.
    Docs. 357, 358, 360, 361, 366, and 372)" (2:19-cv-11326 doc 519)."""
    m = re.search(r"(?:R\.|Rec\.|Record|ECF)\s*(?:Doc(?:ument)?s?\.?|Nos?\.?)\s*(?:Nos?\.?\s*)?" + re.escape(first) +
                  r"((?:\s*(?:,|and|&)\s*(?:and\s+)?\d{1,5}\b)+)", s)
    return [first] + re.findall(r"\d{1,5}", m.group(1)) if m else [first]


def doc_matched_mentions(t, body_start, target, limit=6000):
    """Any sentence of the opening, anchored or not, whose mention cites the decided motion's record number."""
    if not target:
        return []
    fn = footnote_docs(t)
    out = []
    for (a, b) in sentences(t, body_start, limit):
        s = t[a:b]
        if not MOTION_RE.search(s):
            continue
        for m in sentence_mentions(s, a, fn):
            if m.get("doc") == target or target in (m.get("docs") or []) or (m.get("doc") and target in cited_with(s, m["doc"])):
                m["pattern"] += "_docmatch"
                out.append(m)
        if out:
            break
    return out


# A record cite of one motion in the opening of a ruling on several, and the clause it closes or opens. Before Dec. 24, 2026
# a motion's number was read only after the motion's own words, so a ruling that names each filer first and cites the
# motion after it read no moving party for that motion: "one filed by Defendant Officer Nicholas Dowdle (Rec. Doc. 262)"
# (2:22-cv-04587 doc 283), "The second is a Motion to Confirm Arbitration Award filed by Chrysler Capital. R. Doc. 15."
# (2:24-cv-00775 doc 20), "Defendant Crowley Marine Services, Inc. ("CMS") has joined the Motion to Transfer in a separate
# motion.2" (2:23-cv-01708 doc 29), "In the second (R. Doc. 53), Defendant Subsea 7 Marine (US) Inc. ("Subsea 7") requests
# leave" (2:25-cv-00890 doc 59), "a Motion to Dismiss filed by each defendant in this action: Artist Publishing Group, LLC,
# R. Doc. 46; Antonio Anderson, Jr., R. Doc. 47; ..." (2:23-cv-01308 doc 70).
CITE_ANY = re.compile(r"\(?\s*(?:R\.|Rec\.|Record)\s*(?:Doc(?:ument)?s?\.?)\s*(?:Nos?\.?\s*)?"
                      r"(\d{1,5}(?:\s*(?:,|and|&)\s*(?:and\s+)?\d{1,5}\b(?![./-]\d))*)\s*\)?"
                      r"|\(\s*ECF\s+Nos?\.?\s*(\d{1,5}(?:\s*(?:,|and|&)\s*(?:and\s+)?\d{1,5}\b)*)\s*\)"
                      # "(Doc. 72)", the form some chambers use (2:22-cv-02371 doc 98)
                      r"|\(\s*Docs?\.\s*(?:Nos?\.?\s*)?(\d{1,5}(?:\s*(?:,|and|&)\s*(?:and\s+)?\d{1,5}\b)*)\s*\)", re.I)
CLAUSE_START = re.compile(r";|:|(?<=[,)])\s+(?:\d{1,3}\s+)?(?:and\s+)?(?=(?:one|another|the\s+other|the\s+(?:first|second|third|fourth|fifth|last))\b)|"
                          r"\band\s+(?=(?:one|another)\b)|\b(?:also|additionally),?\s+before\s+the\s+court\s+(?:is|are)\b", re.I)
OPENS_CLAUSE = re.compile(r"(?i)^\s*(?:,|and|;)?\s*(?:in\s+)?(?:the\s+)?(?:first|second|third|fourth|fifth|last|other|latter|former)"
                          r"(?:\s+(?:motion|one))?\s*,?\s*$")
CLAUSE_BY = re.compile(r"\b(?:filed|brought|urged|submitted|made|presented|lodged)\s+(?:pro\s+se\s+|separately\s+|jointly\s+|"
                       r"collectively\s+|herein\s+)?(?:by|on\s+behalf\s+of)\s+(?!the\s+court\b|counsel\b|this\s+court\b)|"
                       r"\b(?:motions?|one|another)\s+(?:from|by)\s+(?!the\s+court\b|this\s+court\b|\d|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d)",
                       re.I)
CLAUSE_VERB = re.compile(r"\s*,?\s*(?i:now\s+|also\s+|further\s+|separately\s+|jointly\s+|has\s+also\s+|have\s+also\s+)?"
                         r"(?i:moves?|seeks?|requests?|asks?|has\s+(?:filed|joined|moved)|have\s+(?:filed|joined|moved)|filed|joins?|joined)\b")
LIST_HEAD = re.compile(r"\bby\s+(?:each|all|the\s+following|several|various)\b(?P<rest>[^:;]{0,120}?):", re.I)
LIST_ROLE = re.compile(r"(?i)\b(plaintiffs?|defendants?|third[\s-]party\s+defendants?|intervenors?|claimants?)\b")


def _clause_mention(clause, head):
    """The filer named in one clause: "filed by X", "X's Motion", "X moves" or "X has filed", or, in a list that a "by each
    defendant:" heading opens, the bare name (with the heading's role)."""
    c = re.sub(r"\s+", " ", clause).strip(" ,;")
    c = re.sub(r"(?i)^(?:and\s+)?(?:(?:(?:in|for|as\s+to|with|regarding|on|through|under)\s+)?(?:the|its|his|her|their)\s+"
               r"(?:first|second|third|fourth|fifth|last|other)(?:\s+(?:motion|one))?\s*,?\s*(?:is\s+)?)?", "", c)
    if not c:
        return None
    for m in CLAUSE_BY.finditer(c):
        if by_blocked(c[:m.start()], m.group(0)):
            continue
        raw = cut_name(c[m.end():])
        if raw.strip():
            return raw, "cite_filed_by"
    pms = list(POSSESSIVE_RE.finditer(c))
    for j, pm in enumerate(pms):
        mo = MOTION_RE.search(c, pm.end())
        if not mo:
            continue
        if j + 1 < len(pms) and pms[j + 1].start() < mo.start():
            # a later possessive stands nearer the motion: "Al's Pest Control Service, Inc.'s Motion" (2:23-cv-00752 doc 9)
            continue
        between = ALIAS_RE.sub(" ", c[pm.end():mo.start()])
        if BETWEEN_BAD.search(between) or len(between.split()) > 14:
            continue
        left = _left_name(c[:pm.start() + (1 if pm.group(0) == "s'" else 0)])
        if left and len(left) <= 260 and not re.fullmatch(r"(?i)(?:the\s+)?(?:court|it|this\s+court)", left.strip()):
            return left, "cite_possessive"
    lead = re.match(r"(?:(?:the|a|an)\s+)?(?:[A-Z][\w.&'\-]*|(?i:plaintiffs?|defendants?|third[\s-]party\s+\w+|intervenors?|claimants?|"
                    r"petitioners?|respondents?|movants?))", c)
    if lead:
        cut = cut_name(c)
        v = CLAUSE_VERB.match(c, len(cut)) if cut else None
        if not v:
            # the verb after an alias: 'Defendant Crowley Marine Services, Inc. ("CMS") has joined'
            al = re.match(r"(.{3,260}?\(\s*(?:collectively,?\s*|together,?\s*)?(?:the\s+)?[\"“][^\"“”()]{1,60}[\"”']\s*\))", c)
            if al and CLAUSE_VERB.match(c, al.end()):
                return al.group(1), "cite_subject"
        elif cut.strip():
            return cut, "cite_subject"
        if head is not None and len(c.split()) <= 30 and not re.search(r"(?i)\b(?:motions?|oppos\w*|respon\w*|repl\w*|memorand\w*)\b", c):
            role = LIST_ROLE.search(head)
            name = cut_name(c) or c
            if name.strip():
                return ((role.group(1).rstrip("s") + " " if role and not LIST_ROLE.match(name) else "") + name), "cite_list"
    # 'Defendant Marquette Transportation Company ("Marquette') has filed a Motion in Limine' (2:22-cv-00237 doc 285)
    for m in sentence_mentions(c, 0, {}):
        if m["pattern"] in ("subject_verb", "filed_by", "motion_of", "motion_by", "alias_possessive"):
            return m["raw"], "cite_" + m["pattern"]
    return None


DATE_DAY_BEFORE = re.compile(r"(?i)\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s?$")
DATE_YEAR_AFTER = re.compile(r",\s*(?:19|20)\d\d\b")
CITE_MARK = re.compile(r"(?<=[A-Za-z.,)\"'”])\s?(\d{1,3})(?=[\s,.;]|$)(?!\s+(?:See\s+(?:also\s+)?)?(?:R\.|Rec\.|Record|ECF)\b)")
FOOTNOTE_BODY = re.compile(r"(?:^|\s)\d{1,3}\s+(?:See\s+(?:also\s+)?)?$")


def cite_hits(t, start, end, fn):
    """(start, end, record numbers) of each record cite and each footnote marker whose footnote cites the record, in
    t[start:end]. A footnote's own text, set where the page broke ("... to 1 R. Doc. 9."), is not a cite of the words before
    it (2:23-cv-01708 doc 29)."""
    hits = []
    for c in CITE_ANY.finditer(t, start, end):
        if FOOTNOTE_BODY.search(t[max(0, c.start() - 14):c.start()]):
            continue
        hits.append((c.start(), c.end(), re.findall(r"\d{1,5}", c.group(1) or c.group(2) or c.group(3) or "")))
    for m in CITE_MARK.finditer(t, start, end):
        # the day of a date is not a footnote marker: "Ochsner's motion by April 21, 2026" (2:25-cv-01927 doc 45)
        if DATE_DAY_BEFORE.search(t, max(0, m.start(1) - 12), m.start(1)) or DATE_YEAR_AFTER.match(t, m.end(1)):
            continue
        if m.group(1) in fn and not any(x[0] <= m.start(1) < x[1] for x in hits):
            hits.append((m.start(1), m.end(1), fn[m.group(1)].split(",")))
    return sorted(hits)


def _cite_clause(s, prev, cs, ce, lh, fn):
    """The filer named in the clause of sentence s that the cite at s[cs:ce] closes (or opens); prev is the end of the
    sentence's cite before it."""
    before = s[prev:cs]
    bounds = list(CLAUSE_START.finditer(before))
    clause = before[bounds[-1].end():] if bounds else before
    head = lh.group(0) if lh and lh.end() <= prev + (bounds[-1].end() if bounds else 0) + 1 else None
    if OPENS_CLAUSE.match(clause) or not re.search(r"[A-Za-z]{3}", clause):
        # "In the second (R. Doc. 53), Defendant Subsea 7 ... requests leave"
        after = s[ce:]
        nxt = CITE_ANY.search(after)
        return _clause_mention(after[:nxt.start()] if nxt else after, None)
    got = _clause_mention(clause, head)
    if not got and re.match(r"(?i)\s*,?\s*(?:and|or)\s+(?:(?:a|an|the|its|his|her|their)\s+)?(?:[\w\-()]+\s+){0,4}?motions?\b", clause):
        # 'Plaintiff Willie Davis's ("Plaintiff") Motion to Remand1 and Motion for Leave to File an Amended
        # Complaint.2' (2:25-cv-00030 doc 15): one filer for both motions
        sm = [m for m in sentence_mentions(s[:prev], 0, fn) if m["pattern"] in ("possessive", "filed_by", "alias_possessive")]
        if sm:
            got = (sm[-1]["raw"], "cite_shared")
    if not got and prev:
        # a list that one "filed by" opens: "filed by Intervenor-Defendant Talos QN Exploration LLC (Rec. Docs.
        # 73, 74), Defendant Ecopetrol America, LLC (Rec. Doc. 77), ..." (2:20-cv-03097 doc 110)
        byl = [m for m in CLAUSE_BY.finditer(s[:prev]) if re.match(r"(?i)filed|brought|submitted", m.group(0))]
        gap = CITE_ANY.sub(" ", s[byl[-1].end():cs]) if byl else ""
        if byl and not by_blocked(s[:byl[-1].start()], byl[-1].group(0)) and \
                not re.search(r"(?i)\b(?:motions?|oppos\w*|respon\w*|repl\w*|memorand\w*|moves?|seeks?|requests?|filed|"
                              r"which|who|that|whose|while|because|after|before)\b", gap):
            got = _clause_mention(clause, "filed by")
    return got


def cite_mentions(t, body_start, target, limit=OPENING_CHARS):
    """The filer of the motion `target` from the clause its record cite closes (or opens) in the opening."""
    if not target:
        return []
    fn = footnote_docs(t)
    sents = sentences(t, body_start, limit)
    if not sents:
        return []
    hits = cite_hits(t, sents[0][0], sents[-1][1], fn)
    for i, (a, b) in enumerate(sents):
        s = t[a:b]
        lh = LIST_HEAD.search(s)
        prev = 0
        for hs, he, nums in hits:
            if not a <= hs < b:
                continue
            cs, ce = hs - a, he - a
            if target not in nums:
                prev = ce
                continue
            own = not re.search(r"[A-Za-z]{3}", s[:cs]) and i > 0
            if own:
                # the cite is a sentence of its own, or a marker that opens the next sentence: "... filed by Chrysler
                # Capital. R. Doc. 15." (2:24-cv-00775 doc 20), "... and M. Suzanne Montero. 1" (2:23-cv-05394 doc 36).
                # The clause is the sentence before's last, after its own cites: "filed by plaintiffs Katherine Muslow and
                # Meredith Cunningham (together, "Plaintiffs") 1 and defendant Board of Supervisors ... ("LSU"). 2"
                # (2:19-cv-11793 doc 581)
                pa, pb = sents[i - 1]
                src = t[pa:pb]
                pprev = max([h[1] - pa for h in hits if pa <= h[0] < pb] or [0])
                if pprev:
                    got = _cite_clause(src, pprev, len(src), len(src), LIST_HEAD.search(src), fn)
                else:
                    bounds = list(CLAUSE_START.finditer(src))
                    got = _clause_mention(src[bounds[-1].end():] if bounds else src, None) or (_clause_mention(src, None) if bounds else None)
            else:
                src = s[prev:cs]
                got = _cite_clause(s, prev, cs, ce, lh, fn)
            pair = ONE_OTHER.search(src)
            if pair:
                # "two motions to dismiss ..., one by Heath Martin and the other by the City of Hammond. 1 R. Docs. 30, 31."
                # (2:24-cv-02866 doc 47): the cite lists the two motions in the order the sentence names their filers
                got = (cut_name(pair.group("a" if nums.index(target) == 0 else "b")), "cite_one_other") if len(nums) == 2 else None
            if got and _both_sides(got[0]):
                # "cross motions ... filed by Plaintiff Joy Banner, Ph.D. ("Plaintiff") and Defendants Michael Wright, ...
                # (collectively "Defendants"). 1" (2:23-cv-07296 doc 118): one cite for two sides' motions names no one filer
                got = None
            if got:
                raw, pattern = got
                # a cite set as its own sentence belongs with the sentence before it, which named the filer
                span = (sents[i - 1][0], b) if own else (a, b)
                return [{"raw": raw, "pattern": pattern, "pos": hs, "doc": target, "quote": t[span[0]:span[1]].strip()[:400], "sent": span}]
            prev = ce
    return []


ONE_OTHER = re.compile(r"(?i)\bone\s+(?:(?:filed|brought|submitted)\s+)?by\s+(?P<a>.+?)\s*,?\s+and\s+the\s+other\s+"
                       r"(?:(?:filed|brought|submitted)\s+)?by\s+(?P<b>[^.;:]+)")


def _role_label(word):
    for rx, lab in ROLE_RES:
        if rx.fullmatch(word):
            return lab
    return None


def _both_sides(raw):
    """True when a name list carries a plaintiff-side role and a defendant-side role."""
    sides = {ROLE_SIDE.get(_role_label(m.group(0))) for m in ROLE_ANY.finditer(raw)}
    return "plaintiff" in sides and "defendant" in sides


# One filer for every motion the opening names: "Before the Court are two motions filed by Gregory St. Angelo" (2:22-cv-00009
# doc 458), "The following motions, filed by Plaintiff Hiran Rodriguez, proceeding pro se" (2:25-cv-00197 doc 77), "two motions
# from Dr. Cook" (2:17-cv-05368 doc 346), "a Motion for Summary Judgment (Rec. Doc. 40) and a Motion in Limine (Rec. Doc. 42),
# both filed by the defendant" (2:20-cv-00805 doc 57).
ALL_BY_RE = re.compile(r"\b(?:(?:two|three|four|five|six|seven|eight|several|various|multiple|these|the\s+following|both)\s+(?:[\w\-()]+\s+){0,5}?)?"
                       r"motions\b[^.;:]{0,200}?,?\s*(?:(?:both|all|each)\s+)?(?:filed|brought|urged|submitted)\s+(?:pro\s+se\s+|jointly\s+)?by\s+"
                       r"|\bmotions\s+(?:from|of)\s+(?!the\s+court\b|this\s+court\b)|\b(?:both|each|all)\s+(?:of\s+which\s+were\s+)?filed\s+by\s+", re.I)


def all_by_mention(t, body_start, first_sent):
    """The one filer of every motion before the court, when the first motion sentence names one by-phrase for plural motions."""
    if not first_sent:
        return None
    s = t[first_sent[0]:first_sent[1]]
    m = ALL_BY_RE.search(s)
    if not m or re.search(r"(?i)\bseparately\b|\brespectively\b|\bcross[\s-]*motions?\b", s) or \
            len(list(BY_RE.finditer(s))) + len(list(LOOSE_BY_RE.finditer(s))) > 2:
        return None
    # "filed by plaintiffs Alvin Hills, ... and defendants PAC Housing Group" names two sides (2:23-cv-05740 doc 284)
    tail = s[m.end():]
    if re.search(r"(?i)\bplaintiffs?\b", tail) and re.search(r"(?i)\bdefendants?\b", tail):
        return None
    if not re.search(r"(?i)\bmotions\b|\bboth\b|\beach\b|\ball\b", s[:m.end()]):
        return None
    raw = cut_name(s[m.end():])
    if not raw.strip() or re.match(r"(?i)\s*(?:the\s+)?(?:court|parties)\b", raw):
        return None
    return {"raw": raw, "pattern": "all_by", "pos": first_sent[0] + m.start(), "doc": None, "quote": s.strip()[:400], "sent": first_sent}


def body_start_of(t):
    """Index after the caption heading ("ORDER AND REASONS", "REPORT AND RECOMMENDATION", ...), else 0."""
    m = re.search(r"\b(?:ORDER\s*(?:A\s?ND|&)\s*REASONS?|ORDER\s+AND\s+OPINION|MEMORANDUM\s+(?:ORDER|OPINION|AND\s+ORDER|RULING)(?:\s+AND\s+REASONS)?|"
                  r"REPORT\s+AND\s+RECOMMENDATIONS?|FINDINGS\s+AND\s+RECOMMENDATIONS?|PARTIAL\s+REPORT|REASONS\s+FOR\s+(?:ORDER|JUDGMENT|RULING)|"
                  r"RULING(?:\s+AND\s+ORDER)?|OPINION(?:\s+AND\s+ORDER)?|ORDER|JUDGMENT)\b", t[:8000])
    return m.end() if m else 0

# --------------------------------------------------------------------------------------------- docket text (WO) extraction


WO_NUM_MOTION = re.compile(r"\b(\d{1,5})\s+(?:[\w'/\-]+\s+){0,4}?(?:MOTION|Motion|motion|Objection|OBJECTION|Appeal|APPEAL)s?\b")
WO_BY_END = re.compile(r"\.\s|\.$|;|\s+(?:is|are|was|be|as|on|for|in|to|regarding|pursuant|seeking|and\s+(?:the\s+)?\d+|\d+\s+\w*\s*MOTION)\b|"
                       r",\s+(?:\d+\s|on\b|is\b|as\b|and\s+\d+|in\b|that\b|which\b|for\b|regarding\b|seeking\b|IT\s+IS)|\(|\s-\s|\.\s*Signed", re.I)


DATE_START = re.compile(r"\s*(?:no\s+later\s+than|the\s+deadline|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d|\d{1,2}/\d{1,2}/\d{2,4}|"
                        r"\d{1,2}\s+days|close\s+of|noon|today|tomorrow)", re.I)


def wo_cut(s):
    es = ENTITY_STOP.search(s)
    if es:
        s = s[:es.start(1) + 1] + " "
    for m in WO_BY_END.finditer(s):
        if m.group(0).startswith("."):
            w = re.search(r"([A-Za-z.'&]+)$", s[:m.start()])
            word = w.group(1) if w else ""
            core = word.strip(".").lower()
            if core in ABBREV_WORDS or len(core) <= 1 or re.search(r"(?:[a-z]\.){1,}[a-z]$", core):
                continue
        return s[:m.start()]
    return s[:200]


REF_LIST = re.compile(r"[^.;]{0,160}?(?:R\.?\s*Docs?\.?|Rec\.?\s*Docs?\.?|ECF\s+Nos?\.?|Doc(?:ument)?s?\.)\s*(?:Nos?\.?\s*)?"
                      r"(\d{1,5}(?:\s*(?:,|and|&)\s*(?:and\s+)?\d{1,5})+)", re.I)
# What may stand between two numbered motions of one list ("Defendants' 52 Motion in Limine and 53 Motion for Summary
# Judgment are GRANTED"): motion names. A sentence end, a verdict, a filer, another party's possessive, or a motion's
# object ("re 57 Order") ends the list.
LIST_GAP_BAD = re.compile(r"[.;:]|\b(?:re|as\s+to|grant\w*|den(?:y|ied|ies|ying)\b|moot\w*|dismissed|strik\w*|struck|is|are|was|were|"
                          r"be|filed|by|ordered)\b|\w(?:'s|s'|’s|s’)(?=\s)", re.I)


def carried(wm, flat, wnum, target):
    """The docket text's mention for a motion listed with others under one filer: the possessive before the first motion
    of the list, or the "filed by" after the last."""
    at = [i for i, x in enumerate(wnum) if x[2] == target]
    if not at:
        return None
    i = at[0]
    for j in range(i - 1, -1, -1):
        if LIST_GAP_BAD.search(flat[wnum[j][1]:wnum[i][0]]):
            break
        m = next((m for m in wm if m.get("pattern") == "wo_possessive" and m.get("doc") == wnum[j][2] and m["pos"] < wnum[j][0]), None)
        if m:
            return {**m, "pattern": "wo_list"}
    for j in range(i + 1, len(wnum)):
        if LIST_GAP_BAD.search(flat[wnum[i][1]:wnum[j][0]]):
            break
        m = next((m for m in wm if m.get("pattern") == "wo_filed_by" and m.get("doc") == wnum[j][2]), None)
        if m:
            return {**m, "pattern": "wo_list"}
    return None


def wo_mentions(text):
    """[{raw, pattern, doc, pos}] from the ruling's docket text; doc is the motion's docket number when the text ties one."""
    out = []
    t = re.sub(r"\s+", " ", text or "")
    nums = [(m.start(), m.end(), m.group(1)) for m in WO_NUM_MOTION.finditer(t)]
    for m in re.finditer(r"\bfiled\s+by\s+", t, re.I):
        raw = wo_cut(t[m.end():m.end() + 400])
        if DATE_START.match(raw) or re.search(r"\bSigned\s+by\b", raw):
            continue
        before = t[max(0, m.start() - 260):m.start()]
        if not re.search(r"motion|objection|appeal", before[-220:], re.I):
            continue
        if re.search(r"\b(?:complaint|petition|notice\s+of\s+removal|answer|amended\s+complaint)\b(?:(?!motion).){0,60}$", before, re.I):
            continue
        # the thing filed is named after the decree's last sentence break: "IT IS ORDERED that the Notice of Claim of Lien
        # filed by Larry Fitch ... shall be STRICKEN" (2:19-cv-12264 doc 95) names a lien notice, not the motion
        clause = re.split(r"(?:\.\s+|;\s*|\bORDERED\b|\bthat\s+the\b)", before)[-1]
        if not re.search(r"motion|objection|appeal", clause, re.I):
            continue
        prev = [x for x in nums if x[1] <= m.start() and m.start() - x[1] < 240]
        doc = prev[-1][2] if prev else None
        out.append({"raw": raw, "pattern": "wo_filed_by", "doc": doc, "pos": m.start(), "quote": t[max(0, m.start() - 160):m.end() + 160]})
    for pm in POSSESSIVE_RE.finditer(t):
        after = t[pm.end():pm.end() + 160]
        mo = re.match(r"\s*(?:\(\s*\"[^\"]+\"\s*\)\s*)?(?:(\d{1,5})((?:\s*(?:,|and|&)\s*\d{1,5})*)\s+)?(?:[\w\-()/\"]+\s+){0,8}?(?:motions?|objections?|appeal)\b", after, re.I)
        if not mo:
            continue
        between = after[:mo.end()]
        if BETWEEN_BAD.search(re.sub(r"\b(?:motions?|objections?|appeal)\b", " ", between, flags=re.I)):
            continue
        pre = t[max(0, pm.start() - 220):pm.start() + (1 if pm.group(0) == "s'" else 0)]
        left = _left_name(pre)
        if not left or re.fullmatch(r"(?i)(?:the\s+)?(?:court|courts|it|this\s+court|magistrate\s+judge|magistrate)", left):
            continue
        doc = mo.group(1)
        if not doc:
            # "denying 53 Plaintiff's Motion": the number before the name
            dn = re.search(r"\b(\d{1,5})\s+" + re.escape(left[:40]), pre)
            if dn:
                doc = dn.group(1)
        if not doc:
            dm = re.match(r"[^.;]{0,160}?(?:R\.\s*Doc\.?|Rec\.\s*Doc\.?|ECF\s+No\.?|\(Rec\.?\s*Doc\.?|Doc\.)\s*(\d{1,5})", t[pm.end() + mo.end():], re.I)
            doc = dm.group(1) if dm else None
        # "plaintiffs' re-opened motions to remand (Rec. Docs. 30 and 33)": the mention names every motion cited
        dl = REF_LIST.match(t[pm.end() + mo.end():])
        docs = re.findall(r"\d{1,5}", dl.group(1)) if dl else ([doc] if doc else [])
        if mo.group(2):
            docs = [mo.group(1)] + re.findall(r"\d{1,5}", mo.group(2))
        out.append({"raw": left, "pattern": "wo_possessive", "doc": doc, "docs": docs, "pos": pm.start(), "end": pm.end() + mo.end(),
                    "quote": t[max(0, pm.start() - 160):pm.end() + 160]})
    for m in re.finditer(r"\bMOTION\b[^.;]{0,160}?\bby\s+(?!the\s+court|consent|and\s+through)", t):
        if any(x["pattern"] == "wo_filed_by" and abs(x["pos"] - m.end()) < 40 for x in out):
            continue
        raw = wo_cut(t[m.end():m.end() + 300])
        dm = re.search(r"(\d{1,5})\s*(?:[\w'/\-]+\s+){0,3}$", t[max(0, m.start() - 40):m.start()])
        out.append({"raw": raw, "pattern": "wo_motion_by", "doc": dm.group(1) if dm else None, "pos": m.end() - 3,
                    "quote": t[max(0, m.start() - 60):m.end() + 200]})
    sm = SUA_SPONTE.search(t)
    if sm:
        out.append({"raw": "the Court", "pattern": "wo_sua_sponte", "doc": None, "pos": sm.start(), "court": True, "quote": t[:300]})
    out.sort(key=lambda x: x["pos"])
    return out, [x[2] for x in nums]

# --------------------------------------------------------------------------------------------- sides


def party_context(title, t, wl=None):
    """Plaintiff-side and defendant-side text for matching a movant name to a side: the case title, the opinion's caption,
    and the Westlaw party lists (wl: {"pp": [...], "dp": [...]})."""
    title = title or ""
    parts = re.split(r"\s+v\.?\s+|\s+vs\.?\s+|\s+versus\s+", title, maxsplit=1, flags=re.I)
    tl, tr = (parts[0], parts[1]) if len(parts) == 2 else ("", "")
    cl, cr = caption(t or "")
    wl = wl or {}
    inre = bool(re.match(r"(?i)\s*(?:in\s+re|in\s+the\s+matter)", title)) and len(parts) < 2
    if inre and not (wl.get("pp") and wl.get("dp")):
        # a limitation proceeding's Westlaw list puts the petitioners and every claimant under one heading ("In Re: The
        # Matter of Associated Federal Pilots ...", 2:25-cv-02368 doc 31), so the heading states no side
        wl = {}
    return {
        "title_left": tl, "title_right": tr, "cap_left": cl, "cap_right": cr,
        "wl_pp": wl.get("pp") or [], "wl_dp": wl.get("dp") or [],
        "p_tokens": tokens(tl) | tokens(cl) | set().union(*[tokens(x) for x in (wl.get("pp") or [])] or [set()]),
        "d_tokens": tokens(tr) | tokens(cr) | set().union(*[tokens(x) for x in (wl.get("dp") or [])] or [set()]),
        "inre": inre,
        "ssa": bool(re.search(r"(?i)social\s+security|commissioner", tr)),
    }


def name_side(name, ctx):
    """plaintiff / defendant by where the movant's distinctive words appear in the title, caption, and Westlaw lists."""
    nt = tokens(name)
    if not nt:
        return None, None
    p = nt & ctx["p_tokens"]
    dd = nt & ctx["d_tokens"]
    if p and not dd:
        return "plaintiff", "name_in_" + ("title" if nt & tokens(ctx["title_left"]) else "caption" if nt & tokens(ctx["cap_left"]) else "westlaw")
    if dd and not p:
        return "defendant", "name_in_" + ("title" if nt & tokens(ctx["title_right"]) else "caption" if nt & tokens(ctx["cap_right"]) else "westlaw")
    if p and dd and len(p) != len(dd):
        return ("plaintiff" if len(p) > len(dd) else "defendant"), "name_majority"
    return None, None


ALIAS_PAREN = r'\(\s*(?:(?:collectively|together|hereinafter|jointly)\s*,?\s*)?(?:the\s+)?"([^"()]{1,40})"\s*\)'
# a role, then the party's name in capitals, then its short name: 'defendant Continental Insurance Company's ("Continental")',
# 'Defendant, Louisiana State University and Agricultural and Mechanical College ("LSU")'
ALIAS_DEF = re.compile(
    r"(?<![\w-])(?i:(?P<role>" + ROLE_ANY.pattern + r"(?:\s*(?:,|and|&|/)\s*" + ROLE_ANY.pattern + r")*))\s*,?\s+"
    r"(?:the\s+)?(?P<name>(?:[A-Z][\w&.'\-]*)(?:(?:\s+|,\s+|\s*&\s*)(?:[A-Z][\w&.'\-]*|&|and|of|the|de|du|la|del|von|van|d/b/a)){0,14}?)"
    r"\s*(?:'s|s')?\s*" + ALIAS_PAREN)


# Names a role word heads, or a role alias closes, in the opening and background: "Individual co-defendants Thomas Skinner,
# John Harman, Carlton "Trey" Jones, III, and Larry Hollier (collectively, the "individual Defendants")" (2:19-cv-11793 doc
# 451), "defendants PAC Housing Group, LLC ("PAC"), ..., and Richard Hamlet (collectively, "Defendants")" (2:23-cv-05740 doc
# 284). A word listed on both sides is dropped.
LIST_WORD = r"(?:[A-Z][\w.&'\-]*|&|and|of|the|de|du|la|van|von|d/b/a|f/k/a|a/k/a|n/k/a)"
LIST_GAP = r"(?:\s+|\s*,\s*|\s*\([^()]{0,60}\)\s*,?\s*|\s*[\"“][^\"“”]{1,30}[\"”]\s*)"
ROLE_LIST = re.compile(r"(?<![\w-])(?P<role>(?i:co-?\s?)?(?i:" + ROLE_ANY.pattern + r"))\s*,?\s+(?P<names>[A-Z][\w.&'\-]*(?:" + LIST_GAP + LIST_WORD + r"){0,40})")
ALIAS_LIST = re.compile(r"(?P<names>[A-Z][\w.&'\-]*(?:" + LIST_GAP + LIST_WORD + r"){0,40}?)\s*\(\s*(?:collectively|together|jointly)\s*,?\s*"
                        r"(?:the\s+)?[\"“](?P<alias>[^\"“”]{1,40})[\"”]\s*\)")


def role_sides(t, body_start, chars=8000):
    """{distinctive word: side} for the names listed with a role in t[body_start:body_start+chars]."""
    seen: dict = collections.defaultdict(set)
    seg_end = min(len(t), body_start + chars)

    def note(names, label):
        side = ROLE_SIDE.get(label)
        if side not in ("plaintiff", "defendant"):
            return
        for w in tokens(names):
            seen[w].add(side)
    for m in ROLE_LIST.finditer(t, body_start, seg_end):
        roles, _, _ = split_roles(re.sub(r"(?i)^co-?\s?", "", m.group("role")))
        if roles:
            note(m.group("names"), roles[0])
    for m in ALIAS_LIST.finditer(t, body_start, seg_end):
        am = re.search(r"(?<![A-Za-z])(" + ROLE_ANY.pattern + r")\s*$", m.group("alias"), re.I)
        if am:
            roles, _, _ = split_roles(am.group(1))
            if roles:
                note(m.group("names"), roles[0])
    return {w: next(iter(v)) for w, v in seen.items() if len(v) == 1}


# A party the ruling calls self-represented: "pro se plaintiff Alford Lee Rose" (2:25-cv-01943 doc 42), "Plaintiff—now
# acting pro se—" (2:24-cv-00606 doc 35), "Plaintiff Brandon Keith Jackson, proceeding pro se", "Plaintiff filed a Motion
# to Proceed Pro Se" (2:24-cv-00806 doc 128). Not read: a generic statement ("a pro se plaintiff is still claiming the
# benefit of the courts", "a plaintiff proceeding pro se"; "pro se plaintiff" counts only before a name), and an earlier
# status ("formerly pro se", "who was proceeding pro se").
_PS_GENERIC = r"(?<!\ba )(?<!\ban )(?<!\bany )(?<!\bevery )(?<!\beach )"
_PS_EARLIER = r"(?<!formerly )(?<!previously )(?<!originally )(?<!initially )(?<!then )(?<!then-)(?<!once )(?<!former )"
_PS_ROLE = r"(?P<role>plaintiff|defendant|petitioner|respondent|claimant)s?"
_PS_WORD = r"(?-i:[A-Z][A-Za-z'’\-]*\.?)"
_PS_NAME = r"(?P<name>" + _PS_WORD + r"(?:\s+(?:" + _PS_WORD + r"|de|la|van|von|du|del|der)){0,5})"
_PS_SELF = r"(?:pro\s+se|in\s+proper\s+person|without\s+(?:counsel|an\s+attorney))"
PRO_SE = [
    re.compile(r"(?i)" + _PS_GENERIC + _PS_EARLIER + r"\bpro\s+se\s+" + _PS_ROLE + r"\s+"
               r"(?!(?-i:The|This|That|These|In|On|At|By|For|Is|Was|Has|Had|And|But|Or|To)\b)" + _PS_NAME),
    re.compile(r"(?i)" + _PS_GENERIC + r"\b" + _PS_ROLE + r"\s*,?\s+" + _PS_NAME + r"\s*,?\s*(?:\([^()]{1,40}\)\s*,?\s*)?"
               r"(?:who\s+is\s+|now\s+)?(?:proceeding|appearing|acting|litigating)\s+" + _PS_SELF),
    re.compile(r"(?i)" + _PS_GENERIC + r"\b" + _PS_ROLE + r"\s*(?:—|–|--|-|,)\s*(?:now\s+|who\s+is\s+(?:now\s+)?)?"
               r"(?:proceeding\s+|acting\s+|appearing\s+)?pro\s+se\b"),
    re.compile(r"(?i)" + _PS_GENERIC + r"\b" + _PS_ROLE + r"\s+(?:is\s+(?:now\s+)?|now\s+)?(?:proceeds|proceeding|appears|appearing|"
               r"represents\s+(?:himself|herself|themselves|itself))\s+(?:pro\s+se|in\s+proper\s+person)\b"),
    re.compile(r"(?i)" + _PS_GENERIC + r"\b" + _PS_ROLE + r"(?:\s+" + _PS_NAME + r")?\s+(?:filed\s+a\s+motion|moved)\s+to\s+proceed\s+pro\s+se\b"),
]
_PS_SIDE = {"plaintiff": "plaintiff", "petitioner": "plaintiff", "claimant": "plaintiff", "defendant": "defendant", "respondent": "defendant"}
# A ruling that states counsel enrolled or was retained for a party is not read for pro se status at all: "Pro se
# Plaintiff Sybil K. Reed ... On March 31, 2026, Plaintiff's counsel was enrolled as counsel of record" (Reed v. Jefferson
# Parish, 2:25-cv-01685 doc 21). A negated statement ("no other counsel has enrolled", 2:24-cv-02775 doc 61) does not count.
ENROLLED = re.compile(
    r"(?i)\b(?:counsel|attorneys?|lawyers?)\b(?:(?!\b(?:counsel|attorneys?|lawyers?)\b)[^.;]){0,60}?\benrolled\b"
    r"|\benrolled\s+as\s+(?:counsel|(?:an?\s+)?attorneys?)\b"
    r"|\b(?:retained|obtained|secured|hired)\s+(?:new\s+|an\s+|private\s+|his\s+own\s+|her\s+own\s+)?(?:counsel|an\s+attorney|a\s+lawyer)\b"
    r"|\bnow\s+represented\s+by\b|\bcounsel\s+(?:was|were|has\s+been|had\s+been)\s+appointed\b"
    r"|\b(?:court|judge)\s+(?:has\s+|had\s+)?appointed\s+(?:[\w.’']+\s+){0,4}?(?:counsel|an?\s+attorney)\b")
_ENROLLED_NOT = re.compile(r"(?i)\b(?:no|not|never|nor|yet\s+to|unable|without|failed\s+to|whether)\b[^.;]{0,40}$")


def _enrolled(t: str) -> bool:
    return any(not _ENROLLED_NOT.search(t[max(0, m.start() - 50):m.start() + (m.end() - m.start()) // 2])
               for m in ENROLLED.finditer(t))


def pro_se_sides(*texts, limit=READ_CHARS) -> dict[str, list[str]]:
    """{side: names} for each side ("plaintiff", "defendant") a ruling calls self-represented in the first `limit`
    characters of each text (the opinion, the Written Opinions Report's docket text). A name is the party the ruling
    names ("Alford Lee Rose"); "" stands for the role alone ("Plaintiff—now acting pro se"). {} when a text states that
    counsel enrolled or was retained (ENROLLED)."""
    clean = [re.sub(r"\s+", " ", (raw or "")[:limit]) for raw in texts]
    if any(_enrolled(t) for t in clean):
        return {}
    out: dict[str, set] = {}
    for t in clean:
        for pat in PRO_SE:
            for m in pat.finditer(t):
                name = re.sub(r"[’']s?$", "", (m.groupdict().get("name") or "").strip(" .,"))
                out.setdefault(_PS_SIDE[m.group("role").lower()], set()).add(name if tokens(name) else "")
    return {k: sorted(v) for k, v in sorted(out.items())}


# "Plaintiffs have filed an opposition" in the motion's sentence or the next: the movant is on the other side ("Before the
# Court is a Motion to Stay (Rec. Doc. 154) filed by Sparta Insurance Company ("Sparta"). Plaintiffs have filed an
# opposition", 2:22-cv-02656 doc 325). Not when a third party, a cross-claim, or a counterclaim is in play.
OPPOSER = re.compile(r"(?i)\b(?:the\s+)?(?P<role>plaintiffs?|defendants?)\b(?-i:(?:\s+(?:[A-Z][\w.'\-]*|and|&)){0,8}?)"
                     r"(?:\s*\([^()]{0,40}\))?\s*(?:,\s*)?(?:has|have|had)?\s*(?:timely\s+)?"
                     r"(?:filed\s+(?:an?\s+|their\s+|his\s+|her\s+|its\s+)?(?:memorandum\s+in\s+)?(?:opposition|response\s+in\s+opposition)|"
                     r"oppose[sd]?\b|opposed\b|respond(?:s|ed)?\s+in\s+opposition)")


# "Six of those motions were filed by various Defendants in this case: a motion to dismiss ... by Hilcorp Energy Company
# ...; a 12(b)(6) motion by Chevron Pipeline Company ..." (2:22-cv-01345 doc 156): the heading's role is every listed filer's
HEAD_ROLE = re.compile(r"(?i)\b(?:filed|brought)\s+by\s+(?:each|all|the\s+following|several|various|different|the)?\s*(?:of\s+the\s+)?"
                       r"(?:(?:groups?|sets?)\s+of\s+)?(?P<role>plaintiffs?|defendants?)\b[^:;.]{0,60}:")


def head_side(t, m):
    """The side a "filed by various Defendants:" heading gives a mention that its list holds, when the list names no
    other role."""
    a, b = m["sent"]
    h = HEAD_ROLE.search(t, a, b)
    if not h or not (h.end() <= m.get("pos", -1) < b):
        return None
    d = h.group("role").lower().startswith("d")
    other = r"plaintiffs?" if d else r"defendants?"
    if re.search(r"(?i)\b(?:" + other + r"|third[\s-]party|intervenors?|claimants?|limitation|cross[\s-]?claim\w*|counter[\s-]?\w+)\b",
                 t[h.end():b]):
        return None
    return "defendant" if d else "plaintiff"


def opposed_by(t, sent):
    """The movant's side from who opposes the motion, in the mention's sentence or the next."""
    a, b = sent
    seg = t[a:min(len(t), b + 400)]
    nxt = re.search(r"(?<=[a-z\d)\"”])\.\s+(?=[A-Z])", seg[b - a:])
    if nxt:
        seg = seg[:b - a + nxt.end()]
    if re.search(r"(?i)third[\s-]party|cross[\s-]?(?:claim|motion)|counter[\s-]?(?:claim|plaintiff|defendant)|intervenor|limitation|claimants?\b", seg):
        return None
    sides = {("plaintiff" if m.group("role").lower().startswith("plaintiff") else "defendant") for m in OPPOSER.finditer(seg)}
    if len(sides) != 1:
        return None
    return "defendant" if sides.pop() == "plaintiff" else "plaintiff"


def _short_key(x):
    return re.sub(r"^the\s+", "", re.sub(r"\s+", " ", x or "").strip().lower())


def alias_sides(t, body_start, chars=6000):
    """Short names the opinion defines right after a role and a name, lower-cased, to the role's side: 'defendant Continental
    Insurance Company's ("Continental")' -> {"continental": "defendant"}, so a later "Continental's motion" has a side
    (2:20-cv-02389 doc 1022). Not 'Plaintiff brings claims against Defendants Jonathan Friedman ("Friedman")' read from
    "Plaintiff" (2:22-cv-04007 doc 57): the role must stand next to the name. A short name defined for two sides is left out."""
    seen = {}
    seg = t[body_start:body_start + chars]
    for m in ALIAS_DEF.finditer(seg):
        roles = split_roles(m.group("role"))[0]
        sides = {ROLE_SIDE[r] for r in roles if r in ROLE_SIDE}
        key = _short_key(m.group(len(m.groups())))
        if len(sides) == 1 and key and not ROLE_ANY.fullmatch(key):
            seen.setdefault(key, set()).update(sides)
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


# "one filed by Cemetery Tours NOLA, LLC ("CTN"), 1 the other filed by New Orleans Archdiocesan Cemeteries ... ("NOAC")2
# (together, "Defendants")" (2:21-cv-02051 doc 83): the collective role the sentence gives the named filers, read before
# the title's words, which a plaintiff with a like name can share ("Witches Brew Tours")
COLLECTIVE_ROLE = re.compile(r'\(\s*(?:collectively|together|jointly)\s*,?\s*(?:the\s+)?["“](?P<role>(?:moving\s+)?(?:plaintiffs|defendants))["”]\s*\)', re.I)


def collective_role(t, mention):
    """plaintiff / defendant from a "(collectively, "Defendants")" that closes the opening mention's list."""
    pos = mention.get("pos")
    if not t or pos is None or str(mention.get("pattern", "")).startswith(("wo_", "decretal_words")):
        return None
    end = t.find(". ", pos)
    seg = t[pos:end if end > 0 and end - pos < 700 else pos + 700]
    cm = COLLECTIVE_ROLE.search(seg)
    if not cm:
        return None
    d = cm.group("role").lower().endswith("defendants")
    if re.search(r"(?i)\b(?:" + (r"plaintiffs?" if d else r"defendants?") + r"|third[\s-]party|intervenors?|claimants?)\b", seg[:cm.start()]):
        return None
    return "defendant" if d else "plaintiff"


def side_of(mention, ctx):
    """(side, how) for one cleaned mention."""
    if ctx.get("ssa") and mention.get("clean") and "claimant" in (mention["clean"]["roles"] or mention["clean"]["alias_roles"]):
        return "plaintiff", "role_word_ssa_claimant"
    if mention.get("court"):
        return "court", "sua_sponte"
    if mention.get("joint"):
        return "joint", "joint_motion"
    cn = mention["clean"]
    roles = cn["roles"] or cn["alias_roles"]
    sides = []
    for r in roles:
        if r in ROLE_SIDE:
            sides.append(ROLE_SIDE[r])
    if sides:
        main = sides[0]
        if len(set(sides)) > 1 and {"plaintiff", "defendant"} <= set(sides):
            # "Plaintiffs and Defendants jointly move"
            return "joint", "roles_both_sides"
        return main, "role_word"
    name = cn["name"]
    if re.fullmatch(r"(?i)(?:the\s+)?parties|(?:all\s+)?(?:the\s+)?parties\s+jointly", name or ""):
        return "joint", "parties"
    if name:
        al = (ctx.get("alias_sides") or {}).get(_short_key(name))
        if al:
            return al, "short_name_defined"
        cr = collective_role(ctx.get("t"), mention)
        if cr:
            return cr, "collective_role"
        s, how = name_side(name, ctx)
        if s:
            if GOV_START.search(name) and s:
                return s, how
            return s, how
        rs = ctx.get("role_sides") or {}
        hits = {rs[w] for w in tokens(name) if w in rs}
        if len(hits) == 1:
            return hits.pop(), "role_list"
        if GOV_RE.search(name):
            return "government", "government_name"
    return "unknown", None

# --------------------------------------------------------------------------------------------- one ruling


def pick_wo(mentions, nums, target):
    """The docket-text mention for the decided motion: tied to its number, or untied with no other numbered motion before it."""
    if not mentions:
        return None
    if target:
        for m in mentions:
            if _cites(m, target):
                return m
        for m in mentions:
            if m.get("doc") is None and not any(n[2] != target and n[0] < m["pos"] for n in nums):
                return m
        return None
    return mentions[0]


def _cites(m, target):
    return m.get("doc") == target or target in (m.get("docs") or [])


def pick_opening(mentions, target):
    if not mentions:
        return None
    chosen = None
    if target:
        for m in mentions:
            if _cites(m, target):
                chosen = m
                break
    chosen = chosen or mentions[0]
    cn = chosen.get("clean")
    if cn and not cn["named"] and (cn["roles"] or cn["alias_roles"]):
        for m in mentions:
            if m is chosen or m.get("sent") != chosen.get("sent") or not m.get("clean") or not m["clean"]["named"]:
                continue
            if 0 < m["pos"] - chosen["pos"] < 320 and m["pattern"] in ("filed_by", "motion_of", "motion_by") and \
                    (not m["clean"]["roles"] or m["clean"]["roles"][0] == (cn["roles"] or cn["alias_roles"])[0]):
                merged = dict(m)
                merged["clean"] = dict(m["clean"])
                merged["clean"]["roles"] = cn["roles"] or cn["alias_roles"]
                merged["pattern"] = chosen["pattern"] + "+" + m["pattern"]
                return merged
        # one party named in the role elsewhere in the opening: "Plaintiff Gavin Richard's ("Plaintiff") motion to remand
        # ... On March 6, Plaintiff filed a Motion to Remand" (2:25-cv-00327 doc 15)
        role = (cn["roles"] or cn["alias_roles"])[0]
        if _singular(cn["role_text"] or chosen["raw"]):
            same = [m for m in mentions if m is not chosen and m.get("clean") and m["clean"]["named"]
                    and (m["clean"]["roles"] or m["clean"]["alias_roles"])[:1] == [role]
                    and _singular(m["clean"]["role_text"]) and (m.get("doc") is None or _cites(m, target))]
            if same and len({m["clean"]["name"].lower() for m in same}) == 1:
                merged = dict(same[0])
                merged["clean"] = dict(same[0]["clean"])
                merged["pattern"] = chosen["pattern"] + "+named_" + same[0]["pattern"]
                return merged
    return chosen


def _singular(role_text):
    """True for one party's role word: "Plaintiff", "the Defendant" (not "Plaintiffs", "Defendants")."""
    w = re.findall(r"[A-Za-z\-]+", role_text or "")
    return bool(w) and not w[-1].lower().endswith("s")


def display(cn, raw):
    if cn["name"]:
        return cn["name"]
    if cn["role_text"]:
        return cn["role_text"]
    return raw

# --------------------------------------------------------------------------------------------- one ruling


def _keep(ms):
    return [m for m in ms if m.get("court") or m.get("joint") or m["clean"]["roles"] or m["clean"]["named"]
            or m["clean"]["alias_roles"] or m["clean"]["gov"]]


def _cleaned(ms):
    for m in ms:
        m["clean"] = clean_name(m["raw"])
    return _keep(ms)


# The words that name a motion in a decretal sentence, as outcome_text.per_motion() returns them: "Plaintiffs' 19 Motion
# to Remand", "Defendant Huntington Ingalls Incorporated's Motion for Partial Summary Judgment".
WORDS_POSSESSIVE = re.compile(r"^(?P<who>.{2,200}?)(?:'s|s'|')\s+(?:\(\s*\"[^\"]+\"\s*\)\s*)?(?:\d{1,5}\s+)?"
                              r"(?:[\w\-()/\"]+\s+){0,8}?motions?\b", re.I)


def words_mention(words):
    """A movant mention from the decretal words that name one motion, or None."""
    m = WORDS_POSSESSIVE.match((words or "").translate(QUOTES).strip())
    if not m or re.search(r"(?i)\b(?:court|judge)$", m.group("who").strip()):
        return None
    x = {"raw": m.group("who"), "pattern": "decretal_words", "doc": None, "pos": 0, "quote": (words or "")[:300]}
    x["clean"] = clean_name(x["raw"])
    return x if _keep([x]) else None


NONE = {"movant": "", "named": False, "side": "unknown", "side_how": "", "source": "", "pattern": "", "quote": "", "roles": []}


def _result(m, ctx, source):
    s, how = side_of(m, ctx)
    return {"movant": display(m["clean"], m["raw"])[:160], "named": bool(m["clean"]["named"]), "side": s,
            "side_how": how or "", "source": source, "pattern": m["pattern"], "quote": (m.get("quote") or "")[:400],
            "roles": list(m["clean"]["roles"] or m["clean"]["alias_roles"] or [])}


def read(text_raw, wo_text, title, wl, targets, words=None):
    """The movant of each motion in `targets` (docket numbers; "" where the motion's number is not on file).

    text_raw: the opinion's text; wo_text: the ruling's Written Opinions Report docket text; title: the case title;
    wl: the Westlaw party lists {"pp", "dp"}; words: {docket number: the decretal words that name that motion}.
    One target: the reader the study measured (a mention tied to the motion's number, else the first mention). Several
    targets: a mention tied to that motion's number (in the docket text, in a list of motions under one filer, or in the
    opinion's opening), else the decretal words for that motion; otherwise side "unknown", because the first mention
    can be another motion's filer (Vogel, 2:25-cv-00631 doc 58).
    Returns {target: {movant, named, side, side_how, source, pattern, quote}}."""
    targets = list(dict.fromkeys(str(x or "") for x in targets)) or [""]
    t = normalize(text_raw, limit=READ_CHARS) if text_raw else ""
    ctx = party_context(title, t, wl)
    ctx["t"] = t
    wo_text = wo_text or ""
    wm = _cleaned(wo_mentions(wo_text)[0]) if wo_text else []
    wflat = re.sub(r"\s+", " ", wo_text)
    wnum = [(x.start(), x.end(), x.group(1)) for x in WO_NUM_MOTION.finditer(wflat)]
    bs = body_start_of(t) if t else 0
    ctx["alias_sides"] = alias_sides(t, bs) if t else {}
    ctx["role_sides"] = role_sides(t, bs) if t else {}
    om_raw, first_sent = opening_mentions(t, bs) if t else ([], None)
    om = _cleaned(om_raw)
    single = len(targets) == 1
    all_by = None
    if t and not single:
        ab = all_by_mention(t, bs, first_sent)
        named = {frozenset(tokens(m["clean"]["name"])) for m in om if m.get("clean") and m["clean"]["name"] and not m.get("court")}
        if ab:
            ab = (_cleaned([ab]) or [None])[0]
        # every other filer the opening names must be the same party, and every role it names the same side
        ab_side = side_of(ab, ctx)[0] if ab else None
        if ab and all(not x or x & tokens(ab["clean"]["name"]) for x in named) and all(
                side_of(m, ctx)[0] in (ab_side, "unknown", "court") for m in om if m.get("clean")):
            all_by = ab
    out = {}
    for target in targets:
        if single:
            wpick = pick_wo(wm, wnum, target)
            opick = pick_opening(om, target)
            if t and target and (opick is None or not _cites(opick, target)):
                dm = _cleaned(doc_matched_mentions(t, bs, target))
                if dm and (opick is None or (opick.get("doc") is not None and not _cites(opick, target))):
                    opick = dm[0]
                elif dm and opick is None:
                    opick = dm[0]
            if t and target and (opick is None or not _cites(opick, target)):
                # the filer in the clause the motion's own cite closes: "Defendant HF Hunter Shipping Pte. Ltd. 's Emergency
                # Motion ... (Doc. 78) and Plaintiff's Motion to Stay Release of Vessel Pending Appeal (Doc. 90)"
                # (2:25-cv-00974 doc 92)
                cm = _cleaned(cite_mentions(t, bs, target))
                if cm and (opick is None or (opick.get("doc") not in (None, target)) or
                           cm[0]["sent"][0] <= opick.get("pos", -1) < cm[0]["sent"][1] or
                           # the opening's motion sentence cites this motion, and the first mention comes later (2:25-cv-00974
                           # doc 92: "Defendant HF Hunter ... moves" in a later paragraph)
                           (first_sent and cm[0]["sent"][0] <= first_sent[0] < cm[0]["sent"][1] and opick.get("pos", -1) >= cm[0]["sent"][1]) or
                           # the cite's clause and the first mention give different sides ("Currently pending for decision is Ashley
                           # Baustert's Amended Motion for Fees and Costs (Rec. Doc. 82)" after "Plaintiffs ... show cause",
                           # 2:24-cv-02158 doc 84)
                           (opick.get("doc") is None and side_of(cm[0], ctx)[0] in ("plaintiff", "defendant") and
                            side_of(opick, ctx)[0] not in ("unknown", side_of(cm[0], ctx)[0]))):
                    opick = cm[0]
            if t and opick is None:
                dm = _cleaned(decretal_mentions(t, bs))
                if dm:
                    opick = pick_opening(dm, target)
        else:
            wpick = next((m for m in wm if target and (m.get("doc") == target or target in (m.get("docs") or []))), None)
            if wpick is None and target:
                wpick = carried(wm, wflat, wnum, target)
            # the named filers beside a role ("the Defendants' ... Motion to Dismiss ..., by which Defendants Sher Garner ...
            # seek dismissal") are read as on one motion
            opick = pick_opening([m for m in om if target and _cites(m, target)], target)
            if t and target and opick is None:
                dm = _cleaned(doc_matched_mentions(t, bs, target))
                opick = dm[0] if dm else None
            if t and target and (opick is None or not opick["clean"]["named"]):
                # a named filer beside the motion's cite outranks a role alone ("by the following defendants and groups of
                # defendants: Phillips 66 Pipeline, LLC (R. Doc. 42); ...", 2:22-cv-01345 doc 94)
                cm = _cleaned(cite_mentions(t, bs, target))
                if cm and (opick is None or (cm[0]["clean"]["named"] and side_of(cm[0], ctx)[0] == side_of(opick, ctx)[0])):
                    opick = cm[0]
            if opick is None and words and words.get(target):
                opick = words_mention(words[target])
            if all_by is not None and wpick is None and (opick is None or (
                    not opick["clean"]["named"] and side_of(opick, ctx)[0] == side_of(all_by, ctx)[0])):
                opick = all_by
        per = {label: _result(m, ctx, label) for label, m in (("wo", wpick), ("opinion", opick)) if m}
        chosen = "wo" if "wo" in per else "opinion" if "opinion" in per else None
        # a docket text "X's Motion" that names only a role while the opening names the party: keep the opening's name
        if chosen == "wo" and "opinion" in per and not per["wo"]["named"] and per["opinion"]["named"] and (
                per["opinion"]["side"] == per["wo"]["side"] or per["wo"]["side"] == "unknown"):
            chosen = "opinion"
        # docket text that lists several motions under several filers ("PPG's and DOTD's 14, 17 Motions to Remand") yields to
        # the opening's filer of this motion alone ("plaintiff Plaquemines Parish Government's ("PPG") Motion to Remand (Rec.
        # Doc. 14)", 2:26-cv-00132 doc 39)
        if chosen == "wo" and "opinion" in per and not single and len(wpick.get("docs") or []) > 1 and per["opinion"]["named"] and \
                _cites(opick, target):
            chosen = "opinion"
        if chosen:
            r = dict(per[chosen])
            if r["side"] == "unknown":
                for label in ("wo", "opinion"):
                    if label in per and per[label]["side"] != "unknown":
                        r["side"], r["side_how"] = per[label]["side"], per[label]["side_how"] + "_from_" + label
                        break
            if r["side"] == "unknown" and t and opick is not None and opick.get("sent"):
                side = head_side(t, opick)
                if side:
                    r["side"], r["side_how"] = side, "list_head_role"
            if r["side"] == "unknown" and t and opick is not None and opick.get("sent"):
                side = opposed_by(t, opick["sent"])
                if side:
                    r["side"], r["side_how"] = side, "opposed_by_role"
            out[target] = r
            continue
        # Several motions and no mention tied to this one: not read. (A fallback that took the one party every mention
        # named was right in about three of four checked on Dec. 23, 2026: the plaintiff's motion for leave decided beside
        # the defendants' motions to dismiss took the defendants, 2:25-cv-01826 doc 25.)
        out[target] = dict(NONE)
    return out
