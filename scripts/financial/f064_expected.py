"""Generate test-only fingerprints directly from the independent engine."""

import json
import hashlib
from financial_engine.finance_reference import research_result
from financial_engine.errors import CalculationError
from scripts.financial.f063_verify import ROOT, books


def main():
    hashes = {}
    for name, p, h, v in books():
        if name not in {"baseline", "start_october", "horizon_6"}:
            continue
        model = research_result(ROOT, p, h, v)
        values = {
            k: [
                r.rule_id,
                r.value.code.value
                if isinstance(r.value, CalculationError)
                else r.value,
            ]
            for k, r in model.addresses.items()
        }
        hashes[name] = hashlib.sha256(
            json.dumps(values, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
    print(json.dumps(hashes))


if __name__ == "__main__":
    main()
