"""Build the read-only IFTP rules and address index. Never copy scenario values."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = args.source.read_bytes()
    if sha256(raw).hexdigest() != "064cf4efb26455895db55b02451c19041d07b6b64df77cdc70242b52b105e33c":
        parser.error("unrecognized IFTP source")
    data = json.loads(raw)
    rules = {
        "records": data["records"],
        "addresses": sorted(data["cases"]["baseline"]["parameters"]),
    }
    encoded = json.dumps(rules, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    with os.fdopen(os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(encoded)
    print(sha256(encoded).hexdigest())


if __name__ == "__main__":
    main()
