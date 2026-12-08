"""Restricted JSON loading and cross-reference validation; no policy execution."""
import hashlib
import json
import re
from pathlib import Path

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"

class InputError(ValueError):
    pass

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()

def load(path):
    def pairs(items):
        data = {}
        for k, v in items:
            if k in data:
                raise InputError("duplicate key: " + k)
            data[k] = v
        return data
    with open(path, "rb") as f:
        payload = f.read(262145)
    if len(payload) > 262144:
        raise InputError("input exceeds 256 KiB")
    try:
        return json.loads(payload.decode("utf-8-sig"), object_pairs_hook=pairs,
                          parse_constant=lambda x: (_ for _ in ()).throw(InputError("nonfinite JSON")))
    except (UnicodeError, RecursionError, json.JSONDecodeError) as e:
        raise InputError("invalid or overly nested UTF-8 JSON") from e

def shape(value, spec, path="$"):
    """Implements exactly the schema keywords used by the bundled schemas."""
    if ("const" in spec and value != spec["const"]) or ("enum" in spec and value not in spec["enum"]):
        raise InputError(path + ": unsupported value")
    typ = spec.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}
    if typ and type(value) is not types[typ]:
        raise InputError(path + ": expected " + typ)
    if typ == "object":
        props = spec["properties"]
        missing = set(spec["required"]) - value.keys()
        extra = value.keys() - props.keys()
        if missing or extra:
            raise InputError(f"{path}: missing={sorted(missing)}, unexpected={sorted(extra)}")
        for k, v in value.items():
            shape(v, props[k], f"{path}.{k}")
    elif typ == "array":
        if not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", 100000):
            raise InputError(path + ": array length outside limits")
        for i, v in enumerate(value):
            shape(v, spec["items"], f"{path}[{i}]")
        if spec.get("uniqueItems") and len(set(value)) != len(value):
            raise InputError(path + ": duplicate item")
    elif typ == "string":
        if not spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", 100000):
            raise InputError(path + ": string length outside limits")
        if spec.get("pattern") and not re.fullmatch(spec["pattern"], value):
            raise InputError(path + ": invalid identifier")
        try:
            value.encode()
        except UnicodeError as e:
            raise InputError(path + ": malformed Unicode") from e
    elif typ == "integer" and not spec["minimum"] <= value <= spec["maximum"]:
        raise InputError(path + ": integer outside limits")

def validate(document, name):
    shape(document, json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8")))
    return document

def index(rows, name):
    indexed = {row["id"]: row for row in rows}
    if len(indexed) != len(rows):
        raise InputError("duplicate " + name + " id")
    return indexed

def dependencies(event):
    return set(event.get("requires", [])) | set(event.get("legal_requires", [])) | {w["anchor"] for w in event.get("windows", []) if w["anchor"] != "start"}

class Contract:
    def __init__(self, value):
        self.raw = validate(value, "contract")
        self.clauses = index(value["clauses"], "clause")
        self.events = index(value["events"], "event")
        self.norms = index(value["norms"], "norm")
        self.sources = index(value["legal_sources"], "legal source")
        self.goal = set(value["goal"])
        if "start" in self.events:
            raise InputError("start is a reserved implicit anchor")
        if not self.goal <= self.events.keys():
            raise InputError("unknown goal event")
        for e in self.events.values():
            if e["clause"] not in self.clauses or not (dependencies(e) | set(e.get("excludes", []))) <= self.events.keys():
                raise InputError("unknown event or clause in " + e["id"])
            early = e.get("early_action")
            if early and (early["anchor"] not in self.events or early["anchor"]==e["id"] or early["clause"] not in self.clauses):
                raise InputError("invalid early action anchor or provenance")
            if e["id"] in e.get("excludes", []):
                raise InputError("an event cannot exclude itself")
        for n in self.norms.values():
            if (n["trigger"] not in self.events and n["trigger"] != "start") or n["clause"] not in self.clauses:
                raise InputError("unknown normative trigger or clause")
            if n["actor"] not in value["parties"] or ("beneficiary" in n and n["beneficiary"] not in value["parties"]):
                raise InputError("unknown normative party")
            if "performance" in n and n["performance"] not in self.events:
                raise InputError("unknown performance event")
            if n["kind"] == "obligation" and not {"beneficiary","performance","due_days"} <= n.keys():
                raise InputError("obligation requires beneficiary, performance and due_days")
            credit=n.get("early_credit")
            if credit and (n["kind"]!="obligation" or credit["clause"] not in self.clauses):
                raise InputError("early credit requires an obligation and identifiable clause")
            if n["kind"] == "power" and ("performance" not in n or self.events[n["performance"]]["kind"] != "exercise"):
                raise InputError("power requires an explicit exercise event")
            if "condition" in n:
                creation = self.events.get(n["trigger"],{})
                if n["kind"] != "power" or n["condition"] not in self.events or n["condition"] not in dependencies(creation):
                    raise InputError("power creation event must require its distinct condition")
                if n["trigger"] not in dependencies(self.events[n["performance"]]):
                    raise InputError("exercise must require prior creation of the power")
            if n["kind"] == "termination_effect":
                parent = self.norms.get(n.get("requires_norm"), {})
                event = self.events.get(n["trigger"],{})
                if parent.get("kind") != "power":
                    raise InputError("termination effect must reference its parent power")
                if n["trigger"] != parent.get("performance") and not (
                     event.get("kind")=="termination_effect" and parent.get("performance") in dependencies(event)):
                    raise InputError("termination effect requires distinct validation linked to exercise")
            elif "requires_norm" in n:
                raise InputError("requires_norm is only supported for termination effects")
            if "legal_source" in n and n["legal_source"] not in self.sources:
                raise InputError("unknown legal source")
        self.hash = digest(value)
        self.interpretation = value["interpretation"]

    def cone(self):
        seen, todo = set(), list(self.goal)
        while todo:
            key = todo.pop()
            if key not in seen:
                seen.add(key)
                todo.extend(dependencies(self.events[key]) - seen)
        return seen
