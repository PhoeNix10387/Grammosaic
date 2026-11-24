"""Export the current API schema without creating accounts, tables or model instances."""

import json
from pathlib import Path

from grammosaic.app.http import create_app

if __name__ == "__main__":
    path = Path("frontend/openapi.json")
    path.write_text(json.dumps(create_app().openapi(), indent=2) + "\n")
