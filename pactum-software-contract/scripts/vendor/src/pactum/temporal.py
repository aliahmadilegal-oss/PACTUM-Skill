"""Fixed-prefix temporal evidence for active obligations, not an opinion on law."""

from .deontic import permission
from .model import digest
from .reach import block

KNOWN = {"open", "closed", "conditional"}
UNIT = "relative calendar day; inclusive deadline"
AFTER_DUE_DAYS = 7


def _direct(event, accepted, day, complete):
    if not complete:
        return {"status": "unknown", "reason": "incomplete_trace"}
    blocked = block(event, accepted, day)
    if blocked:
        reason, details = blocked
        return {"status": "closed", "reason": reason, "details": details}
    judgement = permission(event, accepted)
    if judgement == "forbidden":
        return {"status": "closed", "reason": "explicit_prohibition"}
    if judgement == "undetermined":
        return {"status": "conditional", "reason": "unresolved_permission"}
    return {"status": "open", "reason": "direct_transition",
            "extension": [{"event": event["id"], "day": day}]}


def _authorization(event, contract, accepted, complete):
    windows = sorted(event.get("windows", []), key=digest)
    legal = sorted(event.get("legal_requires", []))
    early = event.get("early_action")
    anchors = {w["anchor"] for w in windows} | set(legal)
    if early:
        anchors.add(early["anchor"])
    facts = {k: 0 if k == "start" else accepted.get(k) for k in sorted(anchors)}
    # An unobserved anchor never resolves to day 0 or an inferred date.
    lower = [facts[anchor] + lo for anchor, (lo, _) in _guard_signature(windows, legal).items()
             if facts[anchor] is not None]
    return {"rule": {"windows": windows, "legal_requires": legal, "early_action": early},
            "clause": event["clause"],
            "anchor_days": facts,
            "anchor_status": {k: ("observed" if day is not None else
                                  "not_yet_observed" if complete else "unknown_incomplete_data")
                              for k, day in facts.items()},
            "sources": {k: contract.events[k]["clause"] for k in facts if k != "start"},
            "contractual_lower_bound_day": max(lower, default=None),
            "lower_bound_scope": "resolved contractual guards only; not an earliest execution date"}


def _prerequisites(event, contract, accepted, extension, action_day, complete):
    types = {k: {"operational"} for k in event.get("requires", [])}
    for k in event.get("legal_requires", []):
        types.setdefault(k, set()).add("legal")
    for w in event.get("windows", []):
        if w["anchor"] != "start":
            types.setdefault(w["anchor"], set()).add("window_anchor")
    early = event.get("early_action")
    if early:
        types.setdefault(early["anchor"], set()).add("early_permission_anchor")
    extension_days = {step["event"]: (step["day"], i) for i, step in enumerate(extension)}
    rows = []
    for key, kinds in sorted(types.items()):
        planned = extension_days.get(key)
        rows.append({"event": key, "types": sorted(kinds), "rule_clause": event["clause"],
                     "source_clause": contract.events[key]["clause"],
                     "observed_day": accepted.get(key), "witness_day": planned[0] if planned else None,
                     "witness_index": planned[1] if planned else None,
                     "status": ("observed" if key in accepted else "witness_only" if planned else
                                "not_yet_observed" if complete else "unknown_incomplete_data"),
                     "same_day_as_execution": None if planned is None or action_day is None
                     else planned[0] == action_day})
    return rows


def analyze(contract, norm, accepted, day, complete, by_due, continuation_query):
    event = contract.events[norm["performance"]]
    due = norm["due_day"]
    auth = _authorization(event, contract, accepted, complete)
    phase = {"from_day": day, "due_day": due, "unit": UNIT}
    direct = {**_direct(event, accepted, day, complete), "through_day": day}
    by_due = {**by_due, "through_day": due}
    after_due = {"status": "not_evaluated", "reason": "requires_proven_closed_by_due"}
    if by_due["status"] == "closed":
        # Search from the original prefix, retaining prerequisites before the deadline.
        # The completed first search proves that any conforming witness is later.
        end = due + AFTER_DUE_DAYS
        after_due = {**continuation_query(end), "through_day": end}
    selected = by_due if by_due.get("extension") else after_due
    extension = selected.get("extension", [])
    witness_day = next((step["day"] for step in extension if step["event"] == event["id"]), None)
    earliest = None
    if selected["status"] == "open" and witness_day is not None:
        lower = max(day, auth["contractual_lower_bound_day"] or day,
                    due + 1 if selected is after_due else day)
        if witness_day == lower:
            earliest = lower
    return {"scope": phase, "norm_clause": norm["clause"], "event": event["id"],
            "direct": direct, "by_due": by_due, "after_due": after_due,
            "authorization": auth, "execution_witness_day": witness_day,
            "earliest_proven_day": earliest,
            "earliest_proof": ("conforming_witness_and_no_earlier_day_in_fixed_prefix_scope"
                               if earliest is not None else None),
            "prerequisite_occurrences": _prerequisites(event, contract, accepted, extension, witness_day, complete)}


def inactive(contract, norm, accepted, day, complete):
    event = contract.events[norm["performance"]]
    state = norm["state"]
    status = "unknown" if not complete or state == "early_discharge_undetermined" else "not_applicable"
    omitted = {"status": status, "reason": "incomplete_trace" if not complete else state}
    return {"scope": {"from_day": day, "due_day": norm.get("due_day"), "unit": UNIT},
            "norm_clause": norm["clause"], "event": event["id"], "norm_state": state,
            "direct": dict(omitted), "by_due": dict(omitted), "after_due": dict(omitted),
            "authorization": _authorization(event, contract, accepted, complete),
            "execution_witness_day": None, "earliest_proven_day": None, "earliest_proof": None,
            "prerequisite_occurrences": _prerequisites(event, contract, accepted, [], None, complete)}


def _guard_signature(windows, legal_requires):
    """Conjunctive guards: mandatory occurrence plus inclusive offsets per anchor.

    A non-start zero-minimum open-ended window and a legal prerequisite each
    require a prior occurrence (possibly earlier on the same day). Operational
    prerequisites must not be used to erase a contractual guard.
    """
    grouped = {anchor: (0, None) for anchor in legal_requires}
    for w in windows:
        lo, hi = grouped.get(w["anchor"], (0, None))
        caps = [end for end in (hi, w.get("max")) if end is not None]
        grouped[w["anchor"]] = (max(lo, w.get("min", 0)), min(caps) if caps else None)
    if grouped.get("start") == (0, None):
        del grouped["start"]  # true for all supported relative days
    return grouped


def compare_temporal(left, right):
    left_norms = {n["id"]: n["temporal"] for n in left["norms"] if "temporal" in n}
    right_norms = {n["id"]: n["temporal"] for n in right["norms"] if "temporal" in n}
    result = {}
    for key in sorted(left_norms.keys() | right_norms.keys()):
        sides = [left_norms.get(key), right_norms.get(key)]
        changes, dimensions = {}, {}
        for dimension in ("direct", "by_due", "after_due"):
            statuses = [s[dimension]["status"] if s else "not_applicable" for s in sides]
            comparable = all(status in KNOWN for status in statuses)
            dimensions[dimension] = {"statuses": statuses, "comparable": comparable,
                                     "uncertain": "unknown" in statuses}
            if comparable and statuses[0] != statuses[1]:
                changes[dimension] = statuses
        if all(s and "norm_state" not in s for s in sides):
            a, b = sides
            l, r = (s["authorization"]["rule"] for s in sides)
            # When a different unresolved early-permission envelope confounds the same
            # act, do not infer a resolved change in its effective permission from a
            # window edit. The declared edits and both models are still reported.
            ambiguous_early = (l["early_action"] != r["early_action"]
                               and any(e and e["permission"] == "undetermined"
                                       for e in (l["early_action"], r["early_action"]))
                               and not dimensions["by_due"]["comparable"])
            guards = [_guard_signature(rule["windows"], rule["legal_requires"]) for rule in (l, r)]
            if guards[0] != guards[1] and not ambiguous_early:
                for field in ("windows", "legal_requires"):
                    if l[field] != r[field]:
                        changes.setdefault("authorization", {})[field] = [l[field], r[field]]

            # Compare proven effective permission, not window reachability or raw
            # rule text. A later (even same-day) anchor does not erase a difference
            # at this exact prefix. Silence and unknown are not permission.
            early = [rule["early_action"] for rule in (l, r)]
            if (a["event"] == b["event"] and all(early)
                    and early[0]["anchor"] == early[1]["anchor"]
                    and {e["permission"] for e in early} == {"permitted", "forbidden"}):
                anchor = early[0]["anchor"]
                permitted_index = 0 if early[0]["permission"] == "permitted" else 1
                permitted, forbidden = sides[permitted_index], sides[1 - permitted_index]
                if (all(s["authorization"]["anchor_status"][anchor] == "not_yet_observed" for s in sides)
                        and permitted["direct"]["status"] == "open"
                        and forbidden["direct"]["reason"] == "explicit_prohibition"):
                    changes.setdefault("authorization", {})["early_action"] = early
        result[key] = {"changes": changes, "dimensions": dimensions,
                       "evidence": [{"scope": s["scope"], "norm_clause": s["norm_clause"],
                                     "event": s["event"], "rule_clause": s["authorization"]["clause"]}
                                    if s else None for s in sides]}
    return result
