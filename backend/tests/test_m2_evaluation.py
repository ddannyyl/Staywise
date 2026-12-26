"""The M2 evaluator runs only authored facts and deterministic rules."""

import json
import subprocess
import sys
from pathlib import Path

from scripts.m2_evaluation import ROOT, evaluate


def test_ten_synthetic_cases_match_labeled_decisions_and_scores():
    result = evaluate()

    assert result["dataset_kind"] == "synthetic reviewed facts; deterministic engine only"
    assert result["extraction_quality_measured"] is False
    assert result["cases"]["count"] == 10
    assert result["cases"]["passed"] == 10
    assert result["all_checks_passed"] is True
    assert result["metrics"]["eligibility"] == {"correct": 10, "total": 10}
    assert result["metrics"]["component_status"]["correct"] == result["metrics"]["component_status"]["total"]
    assert result["metrics"]["known_component_values"]["correct"] == result["metrics"]["known_component_values"]["total"]
    assert result["metrics"]["overall_visibility"] == {"correct": 10, "total": 10}
    assert result["metrics"]["repeatability"] == {"identical": 10, "total": 10}
    assert result["metrics"]["invariance"]["checks_passed"] == 3
    assert result["metrics"]["invariance"]["checks_total"] == 3
    assert all(record["source_text_sha256"] for record in result["cases"]["records"])
    geocoder_case = next(record for record in result["cases"]["records"]
                         if record["id"] == "m2-10-geocoded-destination-precision-unknown")
    assert geocoder_case["actual"]["components"]["driving"]["status"] == "known"
    assert geocoder_case["actual"]["components"]["driving"]["value"] == "100.00"
    assert geocoder_case["actual"]["overall"] == "80.27"


def test_cli_outputs_machine_readable_json_and_supports_file_output(tmp_path):
    command = [sys.executable, str(ROOT / "backend" / "scripts" / "m2_evaluation.py")]
    stdout = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
    assert stdout.returncode == 0, stdout.stderr
    report = json.loads(stdout.stdout)
    assert report["all_checks_passed"] is True
    assert report["cases"]["count"] == 10

    output_path = tmp_path / "m2-evaluation.json"
    written = subprocess.run(command + ["--output", str(output_path)], cwd=ROOT,
                             capture_output=True, text=True, check=False)
    assert written.returncode == 0, written.stderr
    assert json.loads(output_path.read_text(encoding="utf-8")) == report
    assert written.stdout == ""
