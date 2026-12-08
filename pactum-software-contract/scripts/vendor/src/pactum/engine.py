"""Bounded explicit-state verification and evidentiary replay."""
from collections import deque
from . import __version__
from .model import Contract, InputError, dependencies, digest, validate
from .norms import evaluate
from .legal import scope
from .graph import closure, cyclic_components
from .reach import bounds, block, continuation
from .interpretation import controlled_pair, delta
from .temporal import analyze as temporal_analysis, inactive as inactive_temporal
from .deontic import permission, projection, scope as deontic_scope

KINDS = {
 "Structural Conflict":"تعارض ساختاری", "Temporal Inconsistency":"ناسازگاری زمانی",
 "Deadlock":"بن‌بست", "Unreachable Goal":"هدف دست‌نیافتنی",
 "Contractual Breach":"نقض تعهد در مدل", "Legal Ambiguity":"ابهام تفسیری",
 "Insufficient Information":"اطلاعات ناکافی", "Permitted Waiting":"انتظار مجاز",
 "Out of Model":"خارج از مدل", "Inconclusive":"نتیجه نامعین",
 "Dependency Cycle":"چرخهٔ وابستگی", "Voluntary Non-performance":"خودداری تصریح‌شده",
 "Performance Path Blocked":"مسیر اجرای تعهد بسته است",
 "Contractual Prohibition":"منع قراردادی گزارش‌شده",
 "Conditional Performance Path":"مسیر اجرای مشروط"}

def steps(path):
    return [{"event": event, "day": day} for event, day in path]

def limits(horizon):
    return {"horizon":horizon, "calendar":"relative calendar days; inclusive event bounds",
            "model":"single occurrence per event; no inference of legal effect"}

def finding(c, label, reason, clauses, path, limit, *, evidence=None):
    return {"kind":label, "label_fa":KINDS[label], "reason":reason, "trace":steps(path),
            "clauses":sorted(set(clauses)), "interpretation":c.interpretation,
            "limits":limit, "evidence":evidence or {}}

def result(c, mode, horizon, **data):
    return {"version":__version__, "mode":mode, "contract_id":c.raw["id"], "contract_version":c.raw["version"],
            "contract_sha256":c.hash, "interpretation":c.interpretation, "limits":limits(horizon),
            "legal_effect":"not_assessed", "legal_reference_layer":scope(c), "deontic_rules":deontic_scope(c), **data}

def core_certificate(c, cone, accepted, day):
    """A reachable prefix plus mandatory internal blockers, not just a cycle."""
    open_nodes = cone - accepted.keys()
    relevant = sorted(c.events)
    for group in cyclic_components(c.events,open_nodes):
        external = set().union(*(dependencies(c.events[k]) - group for k in group))
        if not external <= accepted.keys():
            continue
        # The core is diagnosed only after its external activation and a possible
        # entry window, ignoring only the internal dependency being demonstrated.
        candidates = []
        for k in sorted(group):
            e = c.events[k]
            lo,hi = bounds(e,accepted)
            if not (set(e.get("excludes",[])) & accepted.keys()) and lo<=day and (hi is None or day<=hi):
                candidates.append(k)
        if not candidates:
            continue
        blocked = [k for k in relevant if k not in group and k not in accepted
                   and closure(c.events,{k}) & group]
        return {
            "deadlock_core":sorted(group), "downstream_blocked":blocked,
            "entry_candidates_without_internal_edges":candidates,
            "external_prerequisites":sorted(external),
            "mandatory_internal_blockers":{k:sorted(dependencies(c.events[k]) & group) for k in sorted(group)},
            "proof":"Every member has an unmet mandatory prerequisite inside the same component; no first member can occur under these conjunctive rules.",
            "scope":"goal-relevant component; a separate workflow may still be executable",
            "at_day":day,
        }
    return None

def core_finding(c, cert, path, limit):
    core=cert["deadlock_core"]
    return finding(c,"Deadlock","پیش‌نیازهای بیرونی برقرارند؛ هیچ رخداد هسته نمی‌تواند نخستین رخداد باشد.",
                   [c.events[k]["clause"] for k in core],path,limit,evidence={
                       **cert,"downstream_clauses":sorted({c.events[k]["clause"] for k in cert["downstream_blocked"]})})

def _decision(permissive, strict):
    """Classify paired bounded searches without turning a cap into evidence of silence."""
    if strict == "open":
        return "open"
    if permissive == "closed":
        return "closed"
    if permissive == "open" and strict == "closed":
        return "conditional"
    return "unknown"

def _search_record(row, budget, *, verify=False):
    if verify:
        status = {"reachable":"open","unreachable_within_horizon":"closed","inconclusive":"unknown"}[row["status"]]
        reason = {"open":"witness","closed":"static_proof" if row["static_proof"] else "exhaustive_bound",
                  "unknown":"budget_exhausted"}[status]
        used = row["examined"]
    else:
        status, used = row["status"], row["visited"]
        reason = row.get("reason", "witness")
        if reason == "no_continuation_by_due_day":
            reason = "exhaustive_bound"
    return {"status":status,"stop_reason":reason,"examined":used,"budget":budget}

def _continue_under_policies(c, wide, narrow, target, prefix, day, until, budget):
    targets={target} if isinstance(target,str) else set(target)
    relevant=closure(wide.events,targets)
    scoped=[r for r in deontic_scope(c) if r["permission"]=="undetermined" and r["event"] in relevant
            and r["event"] not in prefix and r["anchor"] not in prefix]
    a=continuation(wide.events,target,prefix,day,until,budget)
    sa=_search_record(a,budget)
    if not scoped:
        return {**a,"search":{"permissive":sa,"strict":None}}
    b=continuation(narrow.events,target,prefix,day,until,budget)
    sb=_search_record(b,budget)
    status=_decision(sa["status"],sb["status"])
    p=(b if status=="open" else a if status in {"conditional","closed"} else {})
    if status=="unknown" and a.get("extension"):
        p={**p,"unqualified_witness":a["extension"]}
    reason={"conditional":"unresolved_permission","unknown":"budget_exhausted"}.get(status,p.get("reason","witness"))
    return {**p,"status":status,"reason":reason,"permission_clauses":sorted({r["clause"] for r in scoped}),
            "search":{"permissive":sa,"strict":sb}}

def replay(c, scenario, *, continuation_budget=2500):
    if type(continuation_budget) is not int or not 1 <= continuation_budget <= 50000:
        raise InputError("state budget must be from 1 to 50000")
    s = validate(scenario, "scenario")
    end = s["horizon"]
    limit = {**limits(end),"continuation_budget_per_obligation":continuation_budget}
    trace_complete = s["complete_through_horizon"]
    complete = trace_complete
    accepted, physical, findings, timeline = {}, [], [], []
    prev = -1
    snapshots = []
    for entry in s["events"]:
        eid, day = entry["event"], entry["day"]
        if not prev <= day <= end:
            raise InputError("scenario events must be ordered and within horizon")
        prev = day
        before = evaluate(c, accepted, day, False)
        physical.append((eid, day))
        e = c.events.get(eid)
        judgement=permission(e,accepted) if e else "not_assessed"
        practical=None if e is None else False
        if e is None:
            status = "unknown_event"
            complete = False
            findings.append(finding(c,"Out of Model","رخداد در مدل تعریف نشده است.",[],physical,limit))
        else:
            why = block(e, accepted, day)
            if why is None:
                accepted[eid] = day
                practical=True
                status = "accepted_in_model"
                if judgement=="forbidden":
                    status="recorded_practical_contractually_forbidden"
                    findings.append(finding(c,"Contractual Prohibition","وقوع پرداخت می‌تواند ثبت شود، با وجود اینکه مدل قراردادی صراحتاً آن را پیش از پذیرش منع می‌کند.",
                                            [e["early_action"]["clause"]],physical,limit,evidence={"physical_event":eid,"day":day,"permission":judgement}))
                elif judgement=="undetermined":
                    status="recorded_practical_permission_undetermined"
                    findings.append(finding(c,"Insufficient Information","سکوت مدل دربارهٔ جواز این اقدام زودهنگام، منع یا جواز را ثابت نمی‌کند.",
                                            [e["early_action"]["clause"]],physical,limit,evidence={"physical_event":eid,"day":day,"permission":judgement}))
            else:
                status, evidence = why
                label = {"duplicate":"Out of Model","missing_prerequisite":"Insufficient Information",
                         "excluded":"Out of Model","outside_window":"Out of Model"}[status]
                related = [e["clause"], *(c.events[k]["clause"] for k in evidence if isinstance(k,str) and k in c.events)]
                timing = {"allowed_bounds":evidence} if status == "outside_window" else {"blocking_events":evidence}
                findings.append(finding(c,label,"رخداد مشاهده شد اما به‌عنوان گذار منطبق پذیرفته نشد: " + status,
                                        related,physical,limit,evidence={"physical_event":eid,**timing}))
                complete = False
        snapshots.append((day,dict(accepted)))
        timeline.append({**entry,"status":status,"occurrence_recorded":True,
                         "admitted_to_contract_model":(None if judgement=="undetermined" and practical else
                                                       practical and judgement!="forbidden"),
                         "admitted_to_practical_model":practical,"practically_possible":practical,
                         "deontic_permission":judgement,
                         "legal_effect":"not_assessed","before":before,"after":evaluate(c, accepted, day, False)})
    compliance=projection(c)
    strict_compliance=projection(c,strict_unknown=True)
    cert = core_certificate(compliance,compliance.cone(),accepted,end)
    if cert is not None:
        findings.append(core_finding(c,cert,physical,limit))
    for omission in s.get("stipulated_declines",[]):
        k,day=omission["event"],omission["day"]
        if day>end or k not in c.events or not any(n["kind"]=="obligation" and n["performance"]==k for n in c.norms.values()):
            raise InputError("stipulated decline must reference a modeled obligation performance within horizon")
        # No same-day order is supplied for omissions: after the day's logged events.
        recorded = next((h for t,h in reversed(snapshots) if t<=day),{})
        duty = next((n for n in evaluate(c,recorded,day,False) if n["performance"]==k and n["state"]=="active"),None)
        if duty is not None and complete and block(c.events[k],recorded,day) is None and permission(c.events[k],recorded) not in {"forbidden","undetermined"}:
            findings.append(finding(c,"Voluntary Non-performance","خودداری در دادهٔ سناریو تصریح شده و اجرا در همان روز در مدل ممکن بوده است.",
                                    [duty["clause"]],[(e,d) for e,d in physical if d<=day],limit,
                                    evidence={"basis":"stipulated_not_inferred","event":k,"day":day,"norm":duty["id"]}))
        else:
            findings.append(finding(c,"Insufficient Information","فعال‌بودن تعهد یا امکان اجرا در زمان خودداری تأیید نشد.",
                                    [c.events[k]["clause"]],[(e,d) for e,d in physical if d<=day],limit,
                                    evidence={"basis":"stipulated_not_inferred","event":k,"day":day}))
    norms = evaluate(c, accepted, end, complete)
    for n in norms:
        if n["kind"] == "obligation" and n["state"] != "active":
            n["temporal"] = inactive_temporal(c,n,accepted,end,complete)
        if n["state"].startswith("breached"):
            findings.append(finding(c,"Contractual Breach","اجرای منطبق تا پایان موعد در مدل رخ نداده است.",
                                    [n["clause"]],physical,limit,evidence={"norm":n["id"],"due_day":n["due_day"]}))
        elif n["state"] == "early_discharge_undetermined":
            findings.append(finding(c,"Insufficient Information","وقوع زودهنگام ثبت شده؛ اثر آن بر ایفای تعهد آینده تعیین نشده است.",
                                    [n["early_credit_clause"],n["clause"]],physical,limit,
                                    evidence={"norm":n["id"],"due_day":n["due_day"],"early_payment_effect":n["contractual_effect"],"source":n["early_credit_source"]}))
        elif n["state"] == "insufficient_information":
            findings.append(finding(c,"Insufficient Information","برای نتیجه‌گیری از نبود رخداد، رد ورودی کامل نیست.",
                                    [n["clause"]],physical,limit,evidence={"norm":n["id"],"due_day":n["due_day"]}))
        elif n["state"] == "active":
            target = n["performance"]
            def query(through):
                return (_continue_under_policies(c,compliance,strict_compliance,target,accepted,end,
                                                 through,continuation_budget)
                        if complete else {"status":"unknown","reason":"incomplete_trace"})
            p = query(n["due_day"])
            n["temporal"] = temporal_analysis(c,n,accepted,end,complete,p,query)
            status = p["status"]
            n["deadline_status"] = "due_today" if end==n["due_day"] else "not_due"
            n["performance_path"] = ("open_now" if n["temporal"]["direct"]["status"] == "open" else "temporarily_blocked") if status=="open" else status
            n["performance_analysis"] = p
            reason = {"conditional":"مسیر عملی تا موعد هست، اما جواز اجرای زودهنگام در مدل تعیین نشده است.",
                      "open":"مسیر قابل بازپخش برای انجام تعهد تا موعد باز است.",
                      "closed":"پیش از سررسید هستیم، اما هیچ ادامهٔ منطبق تا موعد در این مدل وجود ندارد.",
                      "unknown":"نرسیدن موعد برای احراز امکان اجرا کافی نیست؛ داده یا بودجهٔ تحلیل کافی نبود."}[status]
            label = {"conditional":"Conditional Performance Path","open":"Permitted Waiting","closed":"Performance Path Blocked",
                     "unknown":"Inconclusive" if p.get("reason")=="budget_exhausted" else "Insufficient Information"}[status]
            findings.append(finding(c,label,reason,[n["clause"],*p.get("permission_clauses",[])],physical,limit,
                                    evidence={"norm":n["id"],"due_day":n["due_day"],"current_day":end,"continuation":p}))
    # Counterfactual reachability from the last recorded prefix, not claims about omitted real events.
    day = max(0,prev)
    q = (_continue_under_policies(c,compliance,strict_compliance,c.goal,accepted,day,end,continuation_budget)
         if complete else {"status":"unknown","reason":"incomplete_trace"})
    return result(c,"replay",end,scenario_id=s["id"],scenario_sha256=digest(s),trace_complete=trace_complete,
                  goal_scope="practical_occurrences_not_legal_compliance",goal_progress=q,continuation_budget_per_query=continuation_budget,
                  contractual_projection_complete=complete,goal_met=c.goal <= accepted.keys(),
                  timeline=timeline,norms=norms,findings=findings)

def temporal_proof(c, cone):
    # x[v] <= x[u] + weight, checked with an implicit zero-weight super-source.
    edges = []
    for k in sorted(cone):
        e = c.events[k]
        edges.extend((k,d,0,e["clause"]) for d in sorted(dependencies(e)))
        for w in e.get("windows", []):
            edges.append((k,w["anchor"],-w.get("min",0),e["clause"]))
            if "max" in w:
                edges.append((w["anchor"],k,w["max"],e["clause"]))
    dist = dict.fromkeys(cone | {"start"},0)
    predecessor = {}
    last = None
    for _ in dist:
        last = None
        for u,v,weight,clause in edges:
            if dist[v] > dist[u]+weight:
                dist[v] = dist[u]+weight
                predecessor[v] = (u,v,weight,clause)
                last = v
        if last is None:
            return []
    for _ in dist:
        last = predecessor[last][0]
    cycle, cur = [], last
    while not cycle or cur != last:
        edge = predecessor[cur]
        cycle.append(edge)
        cur = edge[0]
    return list(reversed(cycle))

def static(c, cone, horizon):
    limit = limits(horizon)
    groups = cyclic_components(c.events,cone)
    output = []
    for group in groups:
        ev = {"type":"mandatory_dependency_graph","cycle_nodes":sorted(group),
              "edges":[[k,p] for k in sorted(group) for p in sorted(dependencies(c.events[k]) & group)]}
        clauses=[c.events[k]["clause"] for k in group]
        output.append(finding(c,"Dependency Cycle","در گرافِ پیش‌نیازهای لازم یک چرخه هست؛ این به‌تنهایی شاهد فعال‌شدن بن‌بست نیست.",clauses,[],limit,evidence=ev))
        output.append(finding(c,"Structural Conflict","هدف به چرخه‌ای از رخدادهای الزامی بدون رخداد آغازین وابسته است.",clauses,[],limit,evidence=ev))
    ordered = sorted(cone)
    for i, a in enumerate(ordered):
        for b in ordered[i+1:]:
            if b in c.events[a].get("excludes",[]) and a in c.events[b].get("excludes",[]):
                output.append(finding(c,"Structural Conflict","هدف به دو رخداد نیاز دارد که یکدیگر را منع می‌کنند.",
                                      [c.events[a]["clause"],c.events[b]["clause"]],[],limit,
                                      evidence={"type":"mutual_exclusion","events":[a,b]}))
    proof = temporal_proof(c,cone)
    if proof:
        output.append(finding(c,"Temporal Inconsistency","جمع قیدهای زمانی در این چرخه منفی است؛ ترتیب الزامی زمان‌ها ممکن نیست.",
                              [p[3] for p in proof],[],limit,
                              evidence={"type":"negative_cycle","constraints":[
                                  {"from":u,"to":v,"max_difference":w,"clause":cid} for u,v,w,cid in proof],
                                  "sum":sum(p[2] for p in proof)}))
    return output, groups

def _verify(c, horizon, budget=25000):
    if type(horizon) is not int or not 0 <= horizon <= 365:
        raise InputError("horizon must be an integer from 0 to 365")
    if type(budget) is not int or not 1 <= budget <= 50000:
        raise InputError("state budget must be from 1 to 50000")
    limit = {**limits(horizon),"state_budget":budget}
    cone = c.cone()
    fs, cycle_groups = static(c, cone, horizon)
    for f in fs:
        f["limits"] = limit
    proof_of_impossibility = bool(fs)
    ordered = sorted(cone)
    pending = deque([(0, ())])
    parent = {(0, ()): None}
    examined = 0
    capped = False
    goal_state = None
    dead_state = None
    dead_cert = None
    temporal = {}
    def trace(state):
        path = []
        while parent[state] is not None:
            state, evt = parent[state]
            if evt is not None:
                path.append(evt)
        return tuple(reversed(path))
    def push(day, t, prev, event):
        nonlocal capped
        key = (day, tuple(sorted(t.items())))
        if key in parent:
            return
        if len(parent) >= budget:
            capped = True
            return
        parent[key] = (prev,event)
        pending.append(key)
    while pending and (not proof_of_impossibility or (cycle_groups and dead_state is None)):
        state = pending.popleft()
        day, stamps = state
        examined += 1
        times = dict(stamps)
        if c.goal <= times.keys():
            goal_state = state
            break
        allowed = [k for k in ordered if block(c.events[k],times,day) is None]
        frontier = cone - times.keys()
        if dead_state is None and cycle_groups:
            dead_cert = core_certificate(c,cone,times,day)
            if dead_cert is not None:
                dead_state = state
        for k in sorted(frontier):
            e = c.events[k]
            if dependencies(e) <= times.keys():
                lo, hi = bounds(e,times)
                if hi is not None and lo > hi and k not in temporal:
                    temporal[k] = (state, lo, hi)
        # Queue zero-day events alongside time ticks; the first goal is shortest in event-plus-tick transitions.
        for k in allowed:
            push(day, {**times,k:day}, state, (k,day))
        if day < horizon:
            push(day+1,times,state,None)
    if dead_state is not None:
        fs.append(core_finding(c,dead_cert,trace(dead_state),limit))
    for k,(state,lo,hi) in temporal.items():
        fs.append(finding(c,"Temporal Inconsistency","در این مسیر، پنجره‌های زمانی رویداد اشتراک ندارند.",
                          [c.events[k]["clause"],*(c.events[d]["clause"] for d in dependencies(c.events[k]))],
                          trace(state),limit,evidence={"event":k,"bounds":[lo,hi]}))
    goal_clauses=[c.events[k]["clause"] for k in sorted(cone)]
    if capped and goal_state is None and not proof_of_impossibility:
        status = "inconclusive"
        fs.append(finding(c,"Inconclusive","سقف حالت پیش از رسیدن به هدف یا پایان جست‌وجو مصرف شد.",
                          goal_clauses,[],limit,evidence={"examined":examined}))
    elif goal_state is None:
        status = "unreachable_within_horizon"
        witness = dead_state if dead_state is not None else (next((v[0] for v in temporal.values()),None))
        fs.append(finding(c,"Unreachable Goal","با برهان ایستا یا بررسی کامل در افق گزارش‌شده، رسیدن به هدف ممکن نیست.",
                          goal_clauses,trace(witness) if witness is not None else [],limit,
                          evidence={"type":"static_proof" if proof_of_impossibility else "exhaustive_bounded_search","examined":examined}))
    else:
        status = "reachable"
    goal = trace(goal_state) if goal_state is not None else ()
    scenario = None if goal_state is None else {"schema_version":"1.0","id":"goal-witness","horizon":horizon,
                                                "complete_through_horizon":False,"events":steps(goal)}
    dead_witness = None if dead_state is None else {"schema_version":"1.0","id":"deadlock-witness",
                   "horizon":dead_state[0],"complete_through_horizon":False,"events":steps(trace(dead_state))}
    return result(c,"verify",horizon,status=status,examined=examined,budget_reached=capped,
                  exploration_complete=status=="unreachable_within_horizon" and not proof_of_impossibility,
                  deadlock_witness_search_capped=bool(capped and cycle_groups and dead_state is None),
                  static_proof=proof_of_impossibility,goal_trace=steps(goal),
                  goal_scenario=scenario,deadlock_scenario=dead_witness,findings=fs)

def verify(c,horizon,budget=25000):
    """Certain and conditional reachability envelopes for unclassified early actions."""
    explicit=projection(c)
    unresolved=[r for r in deontic_scope(c) if r["permission"]=="undetermined" and r["event"] in explicit.cone()]
    wide=_verify(explicit,horizon,budget)
    sa=_search_record(wide,budget,verify=True)
    if not unresolved:
        return {**wide,"analysis_scope":"explicit_contractual_guards_not_legal_validity",
                "search":{"permissive":sa,"strict":None}}
    strict=_verify(projection(c,strict_unknown=True),horizon,budget)
    sb=_search_record(strict,budget,verify=True)
    searches={"permissive":sa,"strict":sb}
    status=_decision(sa["status"],sb["status"])
    if status=="closed":
        return {**wide,"analysis_scope":"permissive_envelope_no_assumption_of_legal_permission","search":searches}
    if status=="open":
        return {**strict,"analysis_scope":"witness_without_relying_on_undetermined_early_permission","search":searches}
    conditional=status=="conditional"
    premise=finding(c,"Insufficient Information" if conditional else "Inconclusive",
        ("مسیر عملی وجود دارد، اما جواز اجرای زودهنگام برای گواه مسیر منطبق تعیین نشده است." if conditional
         else "بودجهٔ جست‌وجو برای نتیجه‌گیری دربارهٔ وابستگی مسیر به فرض تفسیری کافی نبود."),
        [r["clause"] for r in unresolved],[],limits(horizon),
        evidence={"wide_status":wide["status"],"strict_status":strict["status"],"rules":unresolved,"search":searches})
    return {**wide,"status":"underdetermined" if conditional else "inconclusive",
            "analysis_scope":"conditional_on_unresolved_early_permission" if conditional else "search_budget_inconclusive",
            "goal_trace":[],"goal_scenario":None,"conditional_goal_scenario":wide["goal_scenario"] if conditional else None,
            "unqualified_goal_scenario":None if conditional else wide["goal_scenario"],
            "budget_reached":wide["budget_reached"] or strict["budget_reached"],"findings":[premise],
            "strict_status":strict["status"],"search":searches}


def compare(a,b,scenario, *, continuation_budget=2500):
    changes=controlled_pair(a,b)
    x,y=(replay(c,scenario,continuation_budget=continuation_budget) for c in (a,b))
    diff=delta(x,y)
    operational_only = bool(changes) and all(
        d["target_type"] == "event" and set(d["fields"]) <= {"requires", "excludes"}
        for d in changes
    )
    changed=bool(diff["norm_changes"] or diff["trace_changes"] or diff["observed_goal_semantics"]["different"]
                 or diff["goal_path_semantics"]["different"]
                 or diff["decisive_findings_only_left"] or diff["decisive_findings_only_right"])
    uncertain = bool(diff["unresolved_trace"] or diff["unresolved_norm_changes"]) or diff["goal_path_semantics"]["uncertain"] or any(
        path["uncertain"] for path in diff["obligation_path_semantics"].values()
    )
    uncertain |= any(dimension["uncertain"] for row in diff["temporal"].values()
                     for dimension in row["dimensions"].values())
    temporal_changed = any(row["changes"] for row in diff["temporal"].values())
    observed_effect = (diff["trace_changes"] or diff["observed_goal_semantics"]["different"]
                       or any(set(row["fields"]) - {"performance_path"} for row in diff["norm_changes"]))
    changed = bool(diff["legal_temporal_difference"] or (changed and (not operational_only or observed_effect)))
    comparison_status = ("different" if changed or temporal_changed else "inconclusive"
                         if uncertain else "no_difference_detected")
    early_clauses = {early["clause"] for row in diff["temporal"].values()
                     for early in row["changes"].get("authorization", {}).get("early_action", [])}
    f=finding(a,"Legal Ambiguity","با ورودی ثابت، قرائت‌ها در دست‌کم یک یافته، مسیر یا وضعیت قراردادی فرق دارند؛ برتری حقوقی هیچ‌کدام تعیین نشده.",
              [d["clause"] for d in changes]+sorted(early_clauses),[(e["event"],e["day"]) for e in scenario["events"]],limits(scenario["horizon"]),
              evidence={"interpretations":[a.interpretation,b.interpretation],"rules":changes,"delta":diff}) if changed else None
    return {"version":__version__,"mode":"compare","changed":changed,"comparison_status":comparison_status,
            "findings":[f] if f else [],
            "controlled":{"contract":a.raw["id"],"version":a.raw["version"],"goal":a.raw["goal"],"parties":a.raw["parties"],
                          "scenario_sha256":x["scenario_sha256"],"limits":x["limits"]},
            "temporal_changed":temporal_changed,"uncertain":uncertain,
            "declared_rule_changes":changes,"delta":diff,"runs":[x,y]}
