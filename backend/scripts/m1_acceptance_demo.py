"""Run the synthetic three-entry M1 flow locally; no live providers are called."""

import json
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

from fastapi.testclient import TestClient

from p09_acceptance_support import FakeApifyTransport, FakeGeminiTransport, make_app, run_m1_demo


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="staywise-m1-demo-") as temporary:
        apify = FakeApifyTransport()
        gemini = FakeGeminiTransport()
        with TestClient(make_app(Path(temporary) / "staywise.db", apify, gemini)) as client:
            result = run_m1_demo(client, apify, gemini)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
