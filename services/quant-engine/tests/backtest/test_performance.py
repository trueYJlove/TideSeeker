import json
import subprocess
import sys
from pathlib import Path


def test_tc10_performance_budget() -> None:
    probe = Path(__file__).with_name("performance_probe.py")
    result = subprocess.run(
        [sys.executable, str(probe)],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    metrics = json.loads(result.stdout)
    assert metrics["rows"] == 6_250_000 and metrics["nav_rows"] == 1250
    assert metrics["quantile_rows"] > 0 and metrics["trades"] > 0
    assert metrics["seconds"] <= 5.0 and metrics["rss_bytes"] <= 1_500_000_000, metrics
