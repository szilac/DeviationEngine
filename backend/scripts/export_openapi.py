"""Export FastAPI's schema or regenerate the frontend types without starting the app."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "frontend"
GENERATOR = FRONTEND / "node_modules" / "openapi-typescript" / "bin" / "cli.js"
GENERATED_TYPES = FRONTEND / "src" / "types" / "api.generated.ts"


def schema_json() -> str:
    from app.main import app

    return json.dumps(app.openapi(), ensure_ascii=True)


def render_types(schema: str) -> str:
    if not GENERATOR.is_file():
        raise FileNotFoundError("Run npm ci from frontend/ to install the API type generator.")
    canonical = json.dumps(json.loads(schema), sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    types = subprocess.run(
        ["node", str(GENERATOR), "--default-non-nullable=false"],
        cwd=FRONTEND,
        input=schema,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    ).stdout
    # Carry the full schema version, including constraints with no TypeScript equivalent.
    return f"// OpenAPI SHA-256: {fingerprint}\n{types}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--types", action="store_true", help="Regenerate api.generated.ts")
    args = parser.parse_args()
    sys.path.insert(0, str(BACKEND))
    with tempfile.TemporaryDirectory(prefix="deviation-openapi-") as scratch:
        os.environ["DATA_DIR"] = scratch
        schema = schema_json()
    if args.types:
        GENERATED_TYPES.write_text(render_types(schema), encoding="utf-8", newline="\n")
    else:
        print(schema)
