"""What a question asks for, read from the question itself and never from the model; and whether verified claims answer it.

A claim can be true and still be beside the point. `parse` accepts only whole questions written in a small set of forms: anything else is unsupported, and the model is
not called for it. `check` then requires every verified claim to match the requested medication, location or supplier, metric and operation. This narrows what can be
asked; it is not language understanding. `claims.verify` remains the check that each figure is correct."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .tools import ToolBox

DEFAULT_RANKING = 5
PERIOD_DAYS = range(7, 181)          # the periods the guided lookups accept


@dataclass(frozen=True)
class Spec:
    prefixes: frozenset[str]        # evidence records that may answer
    required: frozenset[str]        # at least one claim per requested item must use one of these
    extra: frozenset[str]           # supporting figures that may accompany them
    horizon_days: int | None = None


def _spec(prefixes: str, required: str, extra: str = "", horizon: int | None = None) -> Spec:
    return Spec(frozenset(prefixes.split()), frozenset(required.split()), frozenset(extra.split()), horizon)


_LEAD_METRICS = "lead_time_p50_days lead_time_p90_days nominal_lead_days"
SPECS: dict[str, Spec] = {
    "stockout_probability": _spec("riskprob", "stockout_probability", "on_hand pending_orders", 7),
    "on_hand": _spec("risk riskprob", "on_hand"),
    "pending_orders": _spec("risk riskprob", "pending_orders", "overdue_orders"),
    "forecast": _spec("risk", "forecast_daily", "", 7),          # one calculation only: the two differ, and the choice between them is not the model's
    "days_of_cover": _spec("risk", "days_of_cover", "on_hand forecast_daily"),
    "expiry": _spec("expiry", "expiring_units_30d", "lots_within_30d", 30),
    "anomalies": _spec("anomaly", "anomaly_events"),
    "replenishment": _spec("reco", "advised_qty", "order_up_to inventory_position open_orders_quantity"),
    "readiness": _spec("readiness", "readiness_state readiness_status evidence_found", "checks_total checks_ok checks_warning checks_blocking checks_unknown"),
    "lead_time": _spec("lead supplier", _LEAD_METRICS, "lead_time_orders_observed"),
    "ranking": _spec("riskprob", "stockout_probability", "", 7),
    "location_anomalies": _spec("flags", "anomaly_flags", "", None),
    # answered by the guided lookups only, never from claims: no evidence record can stand in for them
    "location_waste": _spec("", ""),
    "location_gaps": _spec("", ""),
    "location_orders": _spec("", ""),
}


@dataclass(frozen=True)
class Intent:
    kind: str
    operation: str                          # fact | compare | compare_locations | rank | flags | list
    meds: tuple[str, ...] = ()
    location: str | None = None
    suppliers: tuple[str, ...] = ()
    top_n: int | None = None
    missing: tuple[str, ...] = ()           # what must be asked back before this can be answered
    days: int | None = None                 # the period, where the question has one; never assumed
    locations: tuple[str, ...] = ()         # the two sites of a comparison across locations; `location` is then None


# Metric wording -> kind. Each alternative is a complete noun phrase; a question must consist of one of the forms below and nothing else.
_NOUNS = {
    "stockout_probability": r"(?:estimated )?(?:stockout (?:probability|risk)|(?:probability|chance|risk) of (?:a )?stockout)",
    "on_hand": r"(?:on[- ]hand (?:stock|quantity|units)|stock on hand)",
    "pending_orders": r"(?:open|pending|outstanding) (?:purchase )?orders",
    "forecast": r"(?:(?:forecast(?:ed)? )?(?:daily )?demand forecast|forecast(?:ed)? (?:daily )?demand|forecast)",
    "days_of_cover": r"days of cover",
    "expiry": r"(?:expiry (?:risk|exposure)|units (?:expected|likely|forecast) to expire)",
    "anomalies": r"(?:demand )?anomal(?:y|ies)(?: events)?",
    "replenishment": r"(?:replenishment advice|(?:advised|recommended) (?:re)?order quantity)",     # "recommended quantity" alone can be a dosing question
    "readiness": r"(?:data[- ])?readiness(?: state| status)?",
}
_LEAD_NOUN = r"(?:(?:observed|supplier) )?lead[- ]time"
_ASK = r"(?:(?:what is|what are|what's|show|show me|give me|tell me|check) )?(?:the |any )?"
_HORIZON = r"(?: (?:in|over|within) the (?:next|coming) (?P<days>\d{1,3}) days)?"
_AT = r"(?: at <l>)?"
_ITEMS = r"(?:medications|meds|items|drugs)"
_LIKELY_OUT = r"(?:most likely to (?:stock|run) out|(?:at )?(?:the )?highest (?:stockout (?:risk|probability)|risk of (?:a )?stock(?:ing )?out))"


_COMPARE_ACROSS = ("on_hand", "pending_orders")          # recorded figures; estimates are not put side by side across sites
_PERIOD = r"(?: (?:in|over|for|during) the (?:last|past) (?P<period>\d{1,3}) days)?"


def _forms() -> list[tuple[str, str, str]]:
    """(kind, operation, pattern) over a question in which ids are replaced by <m>, <l>, <s>."""
    out: list[tuple[str, str, str]] = []
    for kind, noun in _NOUNS.items():
        out += [(kind, "fact", rf"{_ASK}{noun} (?:for|of) <m>{_AT}{_HORIZON}"),
                (kind, "fact", rf"(?:are|is) there (?:any |an )?{noun} (?:for|of) <m>{_AT}{_HORIZON}"),
                (kind, "compare", rf"compare (?:the )?{noun} (?:of|for|between) <m> (?:and|with|to|vs) <m>{_AT}{_HORIZON}")]
    for kind in _COMPARE_ACROSS:
        out.append((kind, "compare_locations", rf"compare (?:the )?{_NOUNS[kind]} (?:of|for) <m> (?:at|between) <l> (?:and|with|to|vs) <l>"))
    out += [
        ("location_waste", "list", rf"{_ASK}(?:recorded )?(?:expiry )?waste{_AT}{_PERIOD}"),
        ("location_gaps", "list", rf"(?:which|what) (?:records|data) (?:are|is) missing{_AT}"),
        ("location_orders", "list", rf"{_ASK}(?:open|pending|outstanding) (?:purchase )?orders{_AT}"),
        ("location_orders", "list", rf"(?:which|what) (?:purchase )?orders are (?:open|pending|outstanding){_AT}"),
        ("stockout_probability", "fact", rf"what is the (?:probability|chance) that <m> (?:stocks|runs) out{_AT}{_HORIZON}"),
        ("stockout_probability", "fact", rf"how likely is <m> to (?:stock|run) out{_AT}{_HORIZON}"),
        ("stockout_probability", "fact", rf"will <m> (?:stock|run) out{_AT}{_HORIZON}"),
        ("stockout_probability", "compare", rf"is <m> more likely to (?:stock|run) out than <m>{_AT}{_HORIZON}"),
        ("on_hand", "fact", rf"how (?:much|many units of) <m> (?:is|are|do we have) (?:on hand|in stock){_AT}"),
        ("replenishment", "fact", rf"how many units of <m> should (?:we|i) (?:order|reorder){_AT}"),
        ("readiness", "fact", rf"how ready is the data (?:behind (?:the )?recommendation )?for <m>{_AT}"),
        ("lead_time", "fact", rf"{_ASK}{_LEAD_NOUN} (?:for|of) (?:supplier )?<s>"),
        ("lead_time", "fact", rf"{_ASK}{_LEAD_NOUN} (?:for|of) <m>"),
        ("lead_time", "fact", r"how long does <s> take to deliver"),
        ("lead_time", "compare", rf"compare (?:the )?{_LEAD_NOUN}s? (?:of|for|between) <s> (?:and|with|to|vs) <s>"),
        ("ranking", "rank", rf"which {_ITEMS}{_AT} (?:are|have the) {_LIKELY_OUT}{_AT}{_HORIZON}"),
        ("ranking", "rank", rf"{_ASK}top (?P<top>\d{{1,2}}) stockout risks at <l>{_HORIZON}"),
        ("replenishment", "fact", rf"what (?:re)?order quantity is (?:advised|recommended) for <m>{_AT}"),
        ("readiness", "fact", rf"was the data ready when the recommendation for <m>{_AT} was made"),
        ("location_anomalies", "flags", rf"(?:are|were) there (?:any )?demand anomalies{_AT}(?: in the last 14 days)?"),
    ]
    return out


FORMS = _forms()
_IDS = (("m", r"med-\d+"), ("l", r"loc-[a-z0-9]+"), ("s", r"sup-\d+"))


def parse(question: str, location: str | None = None) -> Intent | None:
    """The requested item, metric, operation and horizon, or None when the whole question is not one of the supported forms."""
    text = " ".join(question.lower().replace("’", "'").split()).rstrip(" ?.!")
    if not text.isascii() or "<" in text:
        return None
    found: dict[str, list[str]] = {"m": [], "l": [], "s": []}
    for token, pattern in _IDS:
        def take(match: re.Match[str], token: str = token) -> str:
            found[token].append(match.group(0).upper())
            return f"<{token}>"
        text = re.sub(rf"\b{pattern}\b", take, text)
    for kind, operation, pattern in FORMS:
        match = re.fullmatch(pattern, text)
        if match is None:
            continue
        groups = match.groupdict()
        spec = SPECS[kind]
        if groups.get("days") and int(groups["days"]) != spec.horizon_days:
            return None                                                  # another horizon is a different question
        meds, locs, sups = found["m"], found["l"], found["s"]
        across = operation == "compare_locations"
        if len(set(meds)) != len(meds) or len(set(sups)) != len(sups) or len(set(locs)) != len(locs) or len(locs) > (2 if across else 1):
            return None
        if across:
            return Intent(kind, operation, tuple(meds), locations=tuple(locs))
        top = int(groups["top"]) if groups.get("top") else None
        if top is not None and not 1 <= top <= 10:
            return None
        needs_location = kind != "lead_time"
        loc = locs[0] if locs else location if needs_location else None
        missing = ("location",) if needs_location and loc is None else ()
        days = None
        if kind == "location_waste":
            days = int(groups["period"]) if groups.get("period") else None
            if days not in PERIOD_DAYS:
                days, missing = None, (*missing, "period")
        return Intent(kind, operation, tuple(meds), loc, tuple(sups), top, missing, days)
    return None


def _ranking_problems(intent: Intent, rendered: list[dict], toolbox: ToolBox) -> list[str]:
    rankings = [r for r in toolbox.results if str(r.get("source_id", "")).startswith(f"riskrank:{intent.location}:")]
    if not rankings:
        return ["a ranking question needs the ranking for that location"]
    items = max((r["items"] for r in rankings), key=len)
    wanted = min(intent.top_n or DEFAULT_RANKING, rankings[0]["series_ranked"])     # the length is the question's or the application's, never the model's
    count = len(rendered)
    if count != wanted or count > len(items):
        return [f"the answer must list the top {wanted} of the ranking"]
    chances = {i["source_id"]: i["p_stockout"] for i in items}
    given = [chances.get(c["source_id"]) for c in rendered]
    if len({c["source_id"] for c in rendered}) != count or given != [i["p_stockout"] for i in items[:count]]:
        return ["the claims must be the top of the ranking, highest first"]
    return []


def _required_groups(intent: Intent, toolbox: ToolBox, wanted_suppliers: set[str]) -> list[frozenset[str]]:
    """Each group needs at least one claim. Where the records hold a more informative figure, a weaker true one does not stand in for it."""
    spec = SPECS[intent.kind]
    if intent.kind == "readiness":
        mine = [r for r in toolbox.results if str(r.get("source_id", "")).startswith(f"readiness:{intent.location}:{intent.meds[0]}:")]
        for field, metric in (("state", "readiness_state"), ("readiness_status", "readiness_status")):
            if any(field in r for r in mine):
                qualifier = {"ready_with_warnings": "checks_warning", "not_ready": "checks_blocking"}
                return [frozenset({metric})] + [frozenset({qualifier[r[field]]}) for r in mine if r.get(field) in qualifier]
    if intent.kind == "lead_time" and any(r.get("supplier_id") in wanted_suppliers and r.get("p90") is not None for r in toolbox.results):
        return [frozenset({"lead_time_p50_days", "lead_time_p90_days"})]
    return [spec.required]


def context(intent: Intent, toolbox: ToolBox) -> str | None:
    """A line the application adds so the reader knows what was left out or how the item was resolved."""
    if intent.kind == "ranking":
        ranked = next(r["series_ranked"] for r in toolbox.results if str(r.get("source_id", "")).startswith(f"riskrank:{intent.location}:"))
        count = min(intent.top_n or DEFAULT_RANKING, ranked)
        return f"The {count} highest of {ranked} medications ranked at {intent.location}; the others, some possibly with the same estimate, are not listed."
    if intent.kind == "lead_time":
        catalog = toolbox.snap._catalog.supplier_id
        supplied = [f"{m} is supplied by {catalog[m]}." for m in intent.meds if m in catalog.index]
        return " ".join([*supplied, "Lead times cover all locations and all received orders to date; a location chosen beside the question does not apply,"
                         " and the guided supplier view, limited to a period, can differ."])
    return None


def check(intent: Intent, rendered: list[dict], toolbox: ToolBox) -> list[dict]:
    """Problems that make verified claims (as returned by `claims.verify`) not an answer to the question; empty when they are."""
    spec = SPECS[intent.kind]
    wanted_suppliers = _wanted_suppliers(intent, toolbox) if intent.kind == "lead_time" else set()
    problems: list[str] = []
    for c in rendered:
        source, entity = c["source_id"], c["entity"]
        if source.split(":")[0] not in spec.prefixes or c["metric"] not in spec.required | spec.extra:
            if intent.kind == "forecast" and c["metric"] == "forecast_daily":
                problems.append("a forecast question is answered from the get_stockout_risk record only")
            else:
                problems.append(f"{c['metric']} does not answer a question about {intent.kind.replace('_', ' ')}")
            continue
        if intent.kind == "lead_time":
            if entity.get("supplier_id") not in wanted_suppliers:
                problems.append("the claim is about another supplier")
            continue
        if entity.get("location_id") != intent.location:
            problems.append(f"the question is about {intent.location}")
        elif intent.operation == "fact" and entity.get("med_id") not in intent.meds:
            problems.append(f"the question is about {', '.join(intent.meds)}")
    if not problems:
        if intent.operation == "compare":
            accepted = _required_groups(intent, toolbox, wanted_suppliers)[0]              # observed figures where the records hold them
            problems += _comparison_problems(intent, rendered, wanted_suppliers or set(intent.meds), accepted)
        elif intent.operation == "rank":
            problems += _ranking_problems(intent, rendered, toolbox)
        elif any(c["claim_type"] != "fact" for c in rendered):
            problems.append("the question asks for figures, not a comparison")
        else:
            stated = {c["metric"] for c in rendered}
            problems += [f"the answer must state {' or '.join(sorted(g))}" for g in _required_groups(intent, toolbox, wanted_suppliers) if not g & stated]
    return [{"reason": p} for p in dict.fromkeys(problems)]


def _comparison_problems(intent: Intent, rendered: list[dict], wanted: set[str], accepted: frozenset[str]) -> list[str]:
    """`wanted`: the two medications, or the two suppliers for a lead-time comparison. Both sides of every claim must be exactly those."""
    for c in rendered:
        if c["claim_type"] != "comparison" or c["metric"] not in accepted:
            return ["a comparison question needs a comparison of the requested figure"]
        first, other = str(c["source_id"]).split(":"), str(c["compared_with"]).split(":")
        if intent.kind == "lead_time":
            pair = {first[1], other[1]}       # kind:supplier:date
        else:
            pair = {first[2], other[2]}       # kind:location:medication:date
            if first[1] != intent.location or other[1] != intent.location:
                return [f"the question is about {intent.location}"]
        if pair != wanted:
            return [f"the comparison must be between {' and '.join(sorted(wanted))}"]
    return []


def _wanted_suppliers(intent: Intent, toolbox: ToolBox) -> set[str]:
    catalog = toolbox.snap._catalog.supplier_id
    return set(intent.suppliers) | {str(catalog[m]) for m in intent.meds if m in catalog.index}
