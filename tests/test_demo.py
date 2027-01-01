"""Integration test: no private DB or network required."""
import json
import math
import pandas as pd
from demo import run_demo


def test_synthetic_demo(tmp_path, monkeypatch):
    # Verify this entry point doesn't use or require the private database.
    monkeypatch.delenv("HOLDINGS13F_DB", raising=False)
    out = tmp_path / "demo"
    summary = run_demo(out)
    assert summary["expected"] == summary["actual"]
    assert summary["actual"]["current_shares"] == 230
    assert math.isclose(summary["metrics"][1]["hhi"], (120**2 + 50**2 + 40**2 + 20**2) / 230**2)
    changes = pd.read_csv(out / "quarterly_changes.csv").set_index("manager_name")
    assert changes.loc["Demo Alpha", "shares_change"] == 20
    assert changes.loc["Demo Beta", "shares_change"] == -30
    assert changes.loc["Demo New", "status"] == "NEW"
    assert changes.loc["Demo Scale", "shares_change"] == 10
    assert "Demo Suspect" not in changes.index
    assert "SYNTHETIC DEMO" in (out / "report.html").read_text(encoding="utf-8")
    assert json.loads((out / "summary.json").read_text())["actual"] == summary["actual"]
    for name in ("common_snapshot.csv", "reconciliation.csv"):
        assert (out / name).is_file()
