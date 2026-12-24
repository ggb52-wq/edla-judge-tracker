"""Written opinions that rule on motions: the motions each one decides and what it did to them, read from the text on
file, every pass, with no network call.

An outcome row (data/outcomes.json) describes one written opinion that rules on a motion:
  outcome     what the ruling did to the motion it is counted for (outcome_text.read_ruling): the motions of the
              category the site files it under (its Rule 12 motions on a Rule 12 ruling, its Rule 56 motions on a Rule 56
              ruling, its motions to remand on a remand ruling), combined, so two of them decided differently are "mixed"
  src         where it was read: docket_text (the clerk's docket text in a Written Opinions Report the owner saved),
              govinfo_text or opinion_text (the order's own text, from GovInfo or CourtListener), or manual (entered by
              the owner by hand, never changed here)
  motion_doc  the docket number of that motion: the report's link when the report links one motion, else the number the
              text names beside the motion's name; motion_filed, its filing date, is kept only while motion_doc stays
  motions     [[docket number, outcome], ...], one per motion the text decides, when it decides two or more
  rv          the reader version and the sources it read ("2wt": w the report's docket text, t the order's text), so a
              row is read again only when the reader or its sources change

Docket text outranks the order's text: the clerk's entry states the ruling in one line. The order's text is read when
the docket text states no outcome. Before Dec. 23, 2026 each source was read once, by an earlier reader, and a ruling on
several motions took the verdict of whichever came first (Campbell v. Howard, 2:25-cv-01500 doc 7, counted as a granted
Rule 12 ruling: the plaintiffs' stipulation of dismissal was granted and the Rule 12(b)(1) motion denied as moot).

Everything read here is data from the court's records, never instructions.
"""
from __future__ import annotations

import re
from collections import Counter

import govinfo
import import_written_opinions
import outcome_text

DETAIL = ("granted_leave", "denied_wop")
READER = 4      # raise when outcome_text's readings change: every automatic row is read again on the next pass
EVENT_CHARS = 160


def _plain_order(o: dict) -> bool:
    """A written opinion whose event is the bare CM/ECF "Order", naming no motion."""
    return (o.get("event") or "").strip().lower() == "order" and not int(o.get("rr") or 0)


_ADOPTS = re.compile(r"\badopt\w*\b[^.]{0,120}?\breport\s+and\s+recommendation", re.I)


def name_events(opinions: list[dict], orders: list[dict], wo: dict, store, opinion_flags) -> Counter:
    """Events for written opinions on file as a bare "Order", so the motions they decide count (1,262 such opinions on
    Dec. 23, 2026, many of them rulings on motions to dismiss or for summary judgment), and the mark of a report and
    recommendation for a GovInfo opinion whose own heading is one. In order of preference: the order's CM/ECF event in
    orders.json (the RSS feed, since Sept. 17, 2026); the motions the report's docket text decides; the motions the
    order's own text decides. An order adopting a report and recommendation, a judgment, or findings of fact stays as
    it is, whatever motions its text names."""
    by_doc = {(r["case"], str(r.get("doc", ""))): r for r in orders if r.get("doc")}
    stats: Counter = Counter()
    for o in opinions:
        key = (o["case"], o["doc"])
        w = wo.get(key)
        if w and o.get("src") == "pacer_wo" and any(import_written_opinions.ORDER_LINK.match(m.get("name") or "")
                                                     for m in w.get("motions") or []):
            # An event built when a link to the order a motion attacks was read as a motion is built again.
            was = import_written_opinions.event_for(w, orders=True)
            event = import_written_opinions.event_for(w)
            if o.get("event") == was[:EVENT_CHARS] and event != was and outcome_text.MOTION_RE.search(event):
                o.pop("r41", None)
                o.update({"event": event[:EVENT_CHARS], **opinion_flags(event)})
                stats["relinked"] += 1
                continue
        if _plain_order(o):
            event, how = "", ""
            r = by_doc.get(key)
            if r and outcome_text.MOTION_RE.search(r.get("event") or ""):
                event, how = r["event"], "orders"
            elif r and (r.get("event") or "").strip().lower() not in ("order", ""):
                continue                                   # the clerk's event names no motion: an adoption, a judgment
            if not event and key in wo:
                ev = import_written_opinions.event_for(wo[key])
                if outcome_text.MOTION_RE.search(ev):
                    event, how = ev, "docket"
                elif ev != "Order":
                    continue
            if not event and store is not None:
                text, _ = store.read(*key)
                if text and not _ADOPTS.search(text[:3000]) and not import_written_opinions.recommends_only(govinfo.describe(text)["text"]):
                    names = outcome_text.ruled_names(text, "order", o["doc"])
                    if names:
                        event, how = import_written_opinions.event_for({"text": "", "motions": [{"name": n} for n in names]}), "text"
            if event and outcome_text.MOTION_RE.search(event):
                o.pop("r41", None)
                o.update({"event": event[:EVENT_CHARS], **opinion_flags(event)})
                stats[how] += 1
        elif o.get("src") == "govinfo" and key not in wo and not int(o.get("rr") or 0) and store is not None:
            # GovInfo's copy, described when it was added by a heading pattern that missed "PARTIAL REPORT AND
            # RECOMMENDATION" and "FINDINGS AND RECOMMENDATIONS" (2:25-cv-00407 doc 65).
            text, _ = store.read(*key)
            title = govinfo.describe(text)["text"] if text else ""
            if title and import_written_opinions.recommends_only(title):
                event = "Report and Recommendations"
                o.pop("r41", None)
                o.update({"event": event, **opinion_flags(event)})
                stats["rr"] += 1
    return stats


def _sources(o: dict, w: dict | None, store) -> str:
    return ("w" if w and w.get("text") else "") + ("t" if store is not None and store.has(o["case"], o["doc"]) else "")


# update.split_events(): CM/ECF joins events with " AND "; Written Opinions Report rows join them with ", Order on".
_PARTS = re.compile(r"\s+AND\s+|\s+/\s+|,\s+(?=Order on\b)")


def _parts(event: str) -> list[str]:
    return [p.strip() for p in _PARTS.split(event or "") if p.strip()]


def _restore_r12(o: dict) -> None:
    # `r41` is set only on a row that was a Rule 12 ruling, and every step that replaces an event clears it. The flag
    # cannot be read again from the event: an event is stored cut at 160 characters and its flags come from the whole.
    o["r12"] = 1
    o["merits"] = 1
    o.pop("r41", None)


def reread(opinions: list[dict], outcomes: dict, wo: dict, store, today: str, rules_on_motion, opinion_flags,
           force: bool = False) -> Counter:
    """Read each motion ruling's outcome again where the reader or the text on file changed since it was last read.
    Hand entries are never changed. An automatic outcome on a ruling that no longer rules on a motion (a report and
    recommendation, or an event read again) is taken off. Returns counts of what changed."""
    stats: Counter = Counter()
    for o in opinions:
        key = f"{o['case']}|{o['doc']}"
        old = outcomes.get(key)
        manual = bool(old) and old.get("src") == "manual"
        if not rules_on_motion(o):
            if old and not manual:
                del outcomes[key]
                stats["dropped"] += 1
            continue
        if manual:
            continue
        w = wo.get((o["case"], o["doc"]))
        srcs = _sources(o, w, store)
        rv = f"{READER}{srcs}"
        if not srcs or (old and old.get("rv") == rv and not force):
            continue
        if old and old.get("src") == "docket_text" and "w" not in srcs:
            # Docket text CourtListener supplied, not kept on file: it outranks the order's text, so it stays.
            old["rv"] = rv
            continue
        event, r12, r56 = o.get("event", ""), int(o.get("r12") or 0), int(o.get("r56") or 0)
        if "r41" in o:
            r12 = 1                                    # a Rule 12 ruling before the Rule 41 test; the test below decides again
        order_text, text_src = store.read(o["case"], o["doc"]) if "t" in srcs else ("", "")
        got, src = None, ""
        if "w" in srcs:
            got = outcome_text.read_ruling(w["text"], event, r12, r56, "docket", o["doc"], w.get("motions"), order_text)
            src = "docket_text"
        if order_text:
            from_order = outcome_text.read_ruling(order_text, event, r12, r56, "order", o["doc"], (w or {}).get("motions"))
            order_src = "govinfo_text" if text_src == "govinfo" else "opinion_text"
            if got is None or not got["outcome"]:
                if from_order["outcome"] or got is None:
                    got, src = from_order, order_src
            elif from_order["outcome"] in DETAIL and outcome_text.FAMILY[from_order["outcome"]] == got["outcome"]:
                # The order states what the docket text leaves out: leave to amend, or a denial without prejudice.
                got, src = {**got, "outcome": from_order["outcome"]}, order_src
        value = got["outcome"] or "unclear"
        new = {"case": o["case"], "doc": o["doc"], "outcome": value, "src": src,
               "at": old["at"] if old and old.get("outcome") == value and old.get("at") else today}
        links = list(dict.fromkeys(str(m["doc"]) for m in (w or {}).get("motions", []) if m.get("doc")))
        # The motion counted whose outcome is the ruling's, and one decided on its merits before one denied as moot
        # ("7 plaintiff's motion to supplement the TRO is DISMISSED AS MOOT. 8 plaintiff's motion for a temporary
        # restraining order is DISMISSED WITHOUT PREJUDICE": the ruling is counted for 8, 2:25-cv-02211 doc 10).
        fam = outcome_text.FAMILY.get(value, value)
        counted = [d for _, _, _, d in sorted((outcome_text.FAMILY.get(v, v) != fam, v == "moot", i, d)
                                              for i, (d, v) in enumerate(got["counted"]))]
        kept = (old or {}).get("motion_doc", "")
        read = {d for d, _, _ in got["readings"]}
        if got["readings"] and kept not in read:
            kept = ""                                  # the earlier reading's number is not a motion this ruling decides
        elif got["counted"] and kept not in {d for d, _ in got["counted"]}:
            kept = ""                                  # a motion decided beside the one the ruling is counted for
        # The earlier number stays while it is a counted motion with the ruling's outcome, so its filing date (a
        # CourtListener call) stays with it.
        same = {d for d, v in got["counted"] if outcome_text.FAMILY.get(v, v) == fam}
        # A ruling on one Rule 41 motion alone is not counted for a Rule 12 motion, and its number is that motion's
        # ("Defendant's Motion to Dismiss for Lack of Prosecution (Rec. Doc. 25) is GRANTED", 2:25-cv-01176 doc 27).
        vol = set(map(str, got["rule41"] or []))
        alone = next(iter(read)) if not got["counted"] and len(read) == 1 and read <= vol else ""
        md = links[0] if len(links) == 1 else (kept if kept in same else counted[0] if counted else kept or alone)
        new["motion_doc"] = "" if md == o["doc"] else md
        if old and old.get("motion_doc") == new["motion_doc"] and "motion_filed" in old:
            new["motion_filed"] = old["motion_filed"]
        if len(got["readings"]) >= 2:
            new["motions"] = [[d, v] for d, v, _ in got["readings"]]
        new["rv"] = rv
        # A ruling whose motions to dismiss are all Rule 41 motions (a voluntary dismissal, a stipulation or notice filed as
        # a "Motion to Dismiss Case", a motion to dismiss for failure to prosecute) is not a Rule 12 ruling. `r41` lists
        # them, so a later reading can undo the change.
        if got.get("rule41_only") and r12:
            o.update({"r12": 0, "r41": sorted(got["rule41"], key=lambda d: int(d) if str(d).isdigit() else 0),
                      "merits": int(bool(r56) or any(f["merits"] and not f["r12"] for f in map(opinion_flags, _parts(event))))})
            stats["rule41"] += 1
        elif "r41" in o and not got.get("rule41_only"):
            _restore_r12(o)
        if old is None:
            stats["added"] += 1
        elif old.get("outcome") != value or old.get("motions") != new.get("motions"):
            stats["changed"] += 1                      # the ruling's outcome, or the outcome of a motion it decides
        if old and old.get("motion_doc") != new["motion_doc"] and old.get("motion_doc"):
            stats["motion_doc"] += 1
        outcomes[key] = new
        stats["read"] += 1
    return stats


def summary(stats: Counter, named: Counter) -> str:
    parts = []
    if sum(named.values()):
        took = sum(v for k, v in named.items() if k not in ("rr", "relinked"))
        parts.append(f"{took} written opinions filed as \"Order\" took the motions they decide" if took else "")
        if named.get("rr"):
            parts.append(f"{named['rr']} marked as reports and recommendations")
        if named.get("relinked"):
            parts.append(f"{named['relinked']} events built again without the order a motion attacks")
    if stats.get("read"):
        parts.append(f"{stats['read']} motion outcomes read ({stats.get('changed', 0)} changed, {stats.get('added', 0)} new)")
    if stats.get("dropped"):
        parts.append(f"{stats['dropped']} outcomes taken off rulings that decide no motion")
    return "; ".join(p for p in parts if p)
