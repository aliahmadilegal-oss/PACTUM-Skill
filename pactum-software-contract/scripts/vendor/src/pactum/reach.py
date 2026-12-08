"""Explicit-state continuation from a fixed factual prefix."""
from collections import deque
from .graph import closure
from .model import dependencies

def bounds(e, times):
    lo, hi = max((times[k] for k in dependencies(e) if k in times), default=0), None
    for w in e.get("windows", []):
        anchor = 0 if w["anchor"] == "start" else times.get(w["anchor"])
        if anchor is None:
            continue
        lo = max(lo, anchor + w.get("min", 0))
        if "max" in w:
            v = anchor + w["max"]
            hi = v if hi is None else min(hi, v)
    return lo, hi

def block(e, times, day):
    if e["id"] in times:
        return "duplicate", [e["id"]]
    missing = dependencies(e) - times.keys()
    if missing:
        return "missing_prerequisite", sorted(missing)
    exclusions = set(e.get("excludes", [])) & times.keys()
    if exclusions:
        return "excluded", sorted(exclusions)
    lo, hi = bounds(e, times)
    if day < lo or (hi is not None and day > hi):
        return "outside_window", [lo, hi]
    return None

def continuation(events, target, accepted, day, until, budget=2500):
    """Return open with a witness, closed with a proof bound, or unknown."""

    targets={target} if isinstance(target,str) else set(target)
    needed = sorted(closure(events,targets))
    if isinstance(target,str) and target in accepted:
        return {"status":"closed","reason":"single_occurrence_already_consumed","visited":0}
    queue = deque([(day,dict(accepted),())])
    seen = {(day,tuple(sorted(accepted.items())))}
    examined, capped = 0, False
    while queue:
        now, history, trace = queue.popleft()
        examined += 1
        if targets <= history.keys():
            return {"status":"open","extension":[{"event":e,"day":d} for e,d in trace],"visited":examined}
        if now>until:
            continue
        options = [(now,{**history,k:now},trace+((k,now),)) for k in needed if block(events[k],history,now) is None]
        if now<until:
            options.append((now+1,history,trace))
        for t,h,p in options:
            state = (t,tuple(sorted(h.items())))
            if state in seen:
                continue
            if len(seen)>=budget:
                capped=True
                continue
            seen.add(state)
            queue.append((t,h,p))
    return {"status":"unknown" if capped else "closed","visited":examined,
            "reason":"budget_exhausted" if capped else "no_continuation_by_due_day"}
