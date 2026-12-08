"""Contractual states only. Legal sources are annotations, never executable law."""

def evaluate(contract, accepted, horizon, complete):
    # Dict insertion order is event order even within the same day.
    order = {"start": (0, -1), **{key: (day, i) for i, (key, day) in enumerate(accepted.items())}}
    result = {}
    power_rows = []
    for key, n in contract.norms.items():
        kind = n["kind"]
        start = order.get(n["trigger"])
        performance = order.get(n.get("performance"))
        relevant = performance is not None and start is not None and performance >= start
        row = dict(id=key, kind=kind, clause=n["clause"], actor=n["actor"],
                   beneficiary=n.get("beneficiary"), trigger=n["trigger"], performance=n.get("performance"),
                   legal_source=n.get("legal_source"), state="not_activated")
        if kind == "obligation" and start is not None:
            due = start[0] + n["due_days"]
            row["due_day"] = due
            early = performance is not None and performance < start
            credit=n.get("early_credit")
            if early:
                row["early_credit_clause"] = credit["clause"] if credit else n["clause"]
                row["early_credit_source"] = "explicit" if credit else "missing"
                row["early_occurrence_day"] = performance[0]
                mode = credit["mode"] if credit else "undetermined"
                row["contractual_effect"] = {"discharges_on_activation":"early_payment_credited_on_activation",
                    "no_credit":"early_payment_no_credit","undetermined":"early_payment_effect_undetermined"}[mode]
            if early and credit and credit["mode"]=="discharges_on_activation":
                row["state"]="fulfilled_by_early_payment"
            elif early and (not credit or credit["mode"]=="undetermined"):
                row["state"]="early_discharge_undetermined"
            elif relevant and performance[0] <= due:
                row["state"] = "fulfilled"
            elif relevant:
                row["state"] = "breached_fulfilled_late"
            elif horizon > due:
                row["state"] = "breached" if complete else "insufficient_information"
            else:
                row["state"] = "active"
        elif kind == "power":
            condition = n.get("condition")
            row["creation_condition"] = condition
            row["condition_observed"] = condition in order if condition else None
            row["creation_recorded"] = start is not None
            row["exercise_admitted"] = relevant
            if start is not None:
                row["state"] = "exercised" if relevant else "available"
            elif row["condition_observed"]:
                row["state"] = "condition_met_creation_unrecorded"
        elif kind in {"liability","remedy"}:
            row["state"] = "not_assessed"
            row["trigger_observed"] = start is not None
        elif kind == "claim_right" and start is not None:
            row["state"] = "basis_triggered_under_model"
        elif kind == "termination_effect":
            power_rows.append((row, n))
        result[key] = row
    for row, n in power_rows:
        parent = result[n["requires_norm"]]
        row["validated_effect_recorded"] = n["trigger"] in order and n["trigger"]!=parent["performance"]
        row["legal_effect"] = "not_assessed"
        if parent["state"] == "exercised":
            row["state"] = "triggered_under_model" if row["validated_effect_recorded"] else "awaiting_validity_confirmation"
    return list(result.values())
