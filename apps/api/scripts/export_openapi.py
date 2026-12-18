"""Write the OpenAPI schema for the web client's type generation (npm run gen:api)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

OUT = Path(__file__).resolve().parents[3] / "apps" / "web" / "lib" / "api" / "openapi.json"
OUT.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
print(f"wrote {OUT}")
