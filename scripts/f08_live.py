"""Supply the local secret over stdin to the isolated, explicit probe."""

import json
import subprocess
import sys

from dotenv import dotenv_values

if len(sys.argv) != 4 or sys.argv[3] not in ("text", "schema", "diagnostic", "catalog"):
    raise SystemExit("Supply a catalog model ID, route and text/schema mode")
key = dotenv_values(".env").get("POLZA_API_KEY")
if not key:
    raise SystemExit("POLZA_API_KEY is missing")
command = [
    "docker",
    "compose",
    "run",
    "--rm",
    "--no-deps",
    "-T",
    "backend",
    "sh",
    "-ec",
    'export KONTUR_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f08_live"; python -m kontur.ai_probe',
]
result = subprocess.run(
    command,
    input=json.dumps(
        dict(key=key, model=sys.argv[1], route=sys.argv[2], mode=sys.argv[3])
    ),
    text=True,
)
sys.exit(result.returncode)
