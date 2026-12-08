"""Controlled pair validation: only declared changes to rules may differ."""
from .model import InputError, digest
from .temporal import compare_temporal

ALLOWED = {"event":{"requires","legal_requires","excludes","windows","early_action"},
           "norm":{"trigger","performance","due_days","condition","early_credit"}}

def canonical(k, value):
    if k in {"requires","legal_requires","excludes"}:
        return sorted(set(value or []))
    if k=="windows":
        return sorted({digest(w) for w in (value or [])})
    return value

def controlled_pair(a,b):
    for k in ("id","version","schema_version","parties","clauses","goal","legal_sources"):
        if a.raw[k]!=b.raw[k]:
            raise InputError("controlled comparison: cannot change "+k)
    if a.interpretation["id"]==b.interpretation["id"]:
        raise InputError("controlled comparison: interpretation IDs must differ")
    declared = {}
    for c in (a,b):
        for d in c.interpretation.get("changes",[]):
            key=d["target_type"],d["target_id"]
            if key in declared:
                raise InputError("controlled comparison: duplicate declaration for "+"/".join(key))
            declared[key]=d
    changes = []
    for kind,old,new in (("event",a.events,b.events),("norm",a.norms,b.norms)):
        if old.keys()!=new.keys():
            raise InputError("controlled comparison: cannot add or remove "+kind+" rules")
        for key in sorted(old):
            fields={k for k in old[key].keys()|new[key].keys() if canonical(k,old[key].get(k))!=canonical(k,new[key].get(k))}
            if not fields:
                continue
            d=declared.pop((kind,key),None)
            if not fields<=ALLOWED[kind] or d is None or fields!=set(d["fields"]) or d["clause"]!=old[key]["clause"]:
                raise InputError("controlled comparison: undeclared or forbidden rule change "+kind+"/"+key)
            changes.append({**d,"before":{k:old[key].get(k) for k in sorted(fields)},
                                 "after":{k:new[key].get(k) for k in sorted(fields)}})
    if declared:
        raise InputError("controlled comparison: declared changes without a matching rule difference")
    return changes

def signature(f, obligation_clause=None):
    """Stable domain signature, independent of search and display metadata."""
    e=f["evidence"]
    keys=("norm","event","physical_event","day","due_day","early_payment_effect","permission","basis",
          "allowed_bounds","blocking_events","deadlock_core","downstream_blocked","cycle_nodes","bounds","at_day")
    core={k:e[k] for k in keys if k in e}
    if obligation_clause is not None:
        core["continuation_status"]=e["continuation"]["status"]
    clauses = [obligation_clause] if obligation_clause is not None else sorted(set(f["clauses"]))
    return {"kind":f["kind"],"clauses":clauses,"evidence":core}

def finding_delta(x, y, obligation_paths):
    sets=[]
    for run in (x,y):
        records = []
        for finding in run["findings"]:
            evidence = finding["evidence"]
            if "continuation" in evidence:
                path = obligation_paths[evidence["norm"]]
                if path["comparable"]:
                    records.append(signature(finding, path["clause"]))
            else:
                records.append(signature(finding))
        sets.append({digest(r):r for r in records})
    a,b=sets
    order=lambda f:(f["kind"], f["clauses"], digest(f))
    return sorted((a[k] for k in a.keys()-b.keys()),key=order),sorted((b[k] for k in b.keys()-a.keys()),key=order)

def path_comparison(progress):
    """Compare conclusions backed by witnesses, permissions or bounded proofs."""
    known = {"open": "proven_open", "conditional": "conditional", "closed": "proven_closed"}
    unknown = {"incomplete_trace": "unknown_incomplete_data", "budget_exhausted": "unknown_budget"}
    statuses = [row.get("status") if row is not None else None for row in progress]
    reasons = [row.get("reason") if row is not None else None for row in progress]
    classes = [
        "not_applicable" if status is None else known.get(status, unknown.get(reason, "unknown_unspecified"))
        for status, reason in zip(statuses, reasons)
    ]
    comparable = all(status in known for status in statuses)
    return {
        "statuses": statuses, "classes": classes, "reasons": reasons, "comparable": comparable,
        "uncertain": any(value.startswith("unknown_") for value in classes),
        "different": comparable and statuses[0] != statuses[1],
    }


def goal_path_semantics(progress):
    return path_comparison(progress)


def obligation_delta(x, y, unverified_events):
    norm_fields=("state","due_day","deadline_status","condition_observed","creation_recorded","exercise_admitted","validated_effect_recorded","contractual_effect")
    left={n["id"]:n for n in x["norms"]}; right={n["id"]:n for n in y["norms"]}
    norms, unresolved = [], []
    paths = {}
    for key in sorted(left):
        a, b = left[key], right[key]
        fields, unverified = {}, {}
        triggers = {a["trigger"], b["trigger"]}
        supporting_events = triggers | {a["performance"], b["performance"],
                                       a.get("creation_condition"), b.get("creation_condition")}
        for field in norm_fields:
            values = a.get(field), b.get(field)
            if values[0] == values[1]:
                continue
            required = triggers if field == "due_day" else supporting_events
            destinations = unverified if required & unverified_events else fields
            destinations[field] = values
        if "performance_analysis" in a or "performance_analysis" in b:
            path = path_comparison((a.get("performance_analysis"), b.get("performance_analysis")))
            performance = [a.get("performance_path"), b.get("performance_path")]
            path["different"] = path["comparable"] and path["statuses"][0] != path["statuses"][1]
            paths[key] = {"clause": a["clause"], "performance_paths": performance, **path}
            if path["different"]:
                fields["performance_path"] = tuple(performance)
        if fields:
            norms.append({"norm": key, "clause": a["clause"], "fields": fields})
        if unverified:
            unresolved.append({"norm": key, "clause": a["clause"], "fields": unverified})
    return norms, paths, unresolved


def observed_trace_delta(x, y):
    trace, unresolved = [], []
    unverified_events = set()
    full_prefix = [x["trace_complete"], y["trace_complete"]]
    invalid_statuses = {"unknown_event", "missing_prerequisite", "duplicate", "excluded", "outside_window"}
    early_permissions = {"permitted", "forbidden", "undetermined"}
    fields_to_compare = ("status", "practically_possible", "deontic_permission", "admitted_to_contract_model")
    for i, (l, r) in enumerate(zip(x["timeline"], y["timeline"])):
        rows = (l, r)
        permissions = {row["deontic_permission"] for row in rows}
        data_gap = any(not full and (row["status"] == "missing_prerequisite"
                       or row["deontic_permission"] in early_permissions)
                       for full, row in zip(full_prefix, rows))
        permission_gap = ("undetermined" in permissions and "forbidden" not in permissions
                          and l["practically_possible"] == r["practically_possible"])
        fields = {key: (l[key], r[key]) for key in fields_to_compare if l[key] != r[key]}
        if data_gap:
            unverified_events.add(l["event"])
        if fields and (data_gap or permission_gap):
            unresolved.append({"step": i, "event": l["event"], "fields": fields,
                               "reason": "incomplete_trace" if data_gap else "unresolved_permission"})
            fields = {}
        if fields:
            trace.append({"step":i,"event":l["event"],"day":l["day"],"before":l["status"],"after":r["status"],"fields":fields})
        full_prefix = [full and row["status"] not in invalid_statuses for full, row in zip(full_prefix, rows)]
    return trace, unresolved, unverified_events


def delta(x,y):
    trace, unresolved_trace, unverified_events = observed_trace_delta(x, y)
    norms, obligation_paths, unresolved_norms = obligation_delta(x, y, unverified_events)
    left,right=finding_delta(x,y,obligation_paths)
    unresolved_norm_ids = {row["norm"] for row in unresolved_norms}
    decisive = [
        [finding for finding in side if finding["kind"] != "Insufficient Information"
         and not ({finding["evidence"].get("event"), finding["evidence"].get("physical_event")} & unverified_events)
         and finding["evidence"].get("norm") not in unresolved_norm_ids]
        for side in (left, right)
    ]
    progress=[{k:r["goal_progress"][k] for k in ("status","reason") if k in r["goal_progress"]} for r in (x,y)]
    goals = [x["goal_met"], y["goal_met"]]
    observed_comparable = x["contractual_projection_complete"] and y["contractual_projection_complete"]
    temporal = compare_temporal(x,y)
    return {"temporal":temporal,
            "legal_temporal_difference":any("authorization" in row["changes"] for row in temporal.values()),
            "goal":goals,"goal_progress":progress,
            "goal_path_semantics":goal_path_semantics(progress),"obligation_path_semantics":obligation_paths,
            "observed_goal_semantics":{"comparable":observed_comparable,
                                       "different":observed_comparable and goals[0]!=goals[1]},
            "norm_changes":norms,"trace_changes":trace,
            "unresolved_trace":unresolved_trace,"unresolved_norm_changes":unresolved_norms,
            "findings_only_left":left,"findings_only_right":right,
            "decisive_findings_only_left":decisive[0],"decisive_findings_only_right":decisive[1]}
