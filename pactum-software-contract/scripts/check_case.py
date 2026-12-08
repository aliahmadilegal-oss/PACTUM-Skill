"""Run the pinned PACTUM core on a host-authored model, without a UI or network."""
import json
import sys
from pathlib import Path

SOURCE_SHA = "bbefa2714e5a9cca4608623363d21a79c8af52ee"
VENDOR = Path(__file__).resolve().parent / "vendor"
sys.path.insert(0, str(VENDOR / "src"))
from pactum.engine import replay, compare
from pactum.model import Contract, InputError, digest, load

def run(value):
    if type(value) is not dict or set(value) not in ({"contract", "scenario"}, {"contract", "alternative", "scenario"}):
        raise InputError("case needs contract, scenario, and optionally alternative")
    contract, scenario = Contract(value["contract"]), value["scenario"]
    if "alternative" in value:
        result = compare(contract, Contract(value["alternative"]), scenario)
    else:
        result = replay(contract, scenario)
    return {"execution": "PACTUM_CORE_RAN", "core_source": SOURCE_SHA,
            "input_sha256": digest(value), "result": result}

def main(argv):
    if len(argv) != 1:
        print("usage: python check_case.py case.json", file=sys.stderr)
        return 2
    try:
        output = run(load(argv[0]))
    except (InputError, OSError, UnicodeError) as error:
        print(json.dumps({"execution": "NOT_RUN_TO_COMPLETION", "error": str(error)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(output, ensure_ascii=True, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
