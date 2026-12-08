"""Explicit permission evidence; not the practical transition graph.

'Undetermined' means no decision from the supplied model, not implicit permission.
"""
from copy import copy

def permission(event, factual_prefix):
    rule=event.get("early_action")
    if not rule:
        return "not_specified"
    return "outside_early_scope" if rule["anchor"] in factual_prefix else rule["permission"]

def projection(contract, *, strict_unknown=False):
    """Project a compliance query, preserving the original practical graph."""
    view=copy(contract)
    view.events={}
    for key,event in contract.events.items():
        rule=event.get("early_action")
        policy=rule and (rule["permission"]=="forbidden" or (strict_unknown and rule["permission"]=="undetermined"))
        view.events[key]=({**event,"requires":sorted(set(event.get("requires",[])) | {rule["anchor"]})}
                          if policy else event)
    return view

def scope(contract):
    return [{"event":e["id"],**e["early_action"]} for e in contract.events.values() if e.get("early_action")]
