"""Provenance and scope only; legal interpretations are never computed here."""
def scope(contract):
    return {"effect":"not_assessed",
            "references":list(contract.sources.values()),
            "policy":"Sources are annotations, not executable rules or proof of authenticity."}
