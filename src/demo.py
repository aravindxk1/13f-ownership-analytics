"""Self-contained synthetic walkthrough of the 13F analytics engine.

No private database, API key, network request or real holding is required.
Run from the repository root: python -m src.demo
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import tempfile
from pathlib import Path

import duckdb
import pandas as pd

# Match the package layout and imports used by src.cli.
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

from snapshot import build_ownership_snapshot
from changes import compare_quarters
import vintages

TICKER = "AAPL"
CUSIP = "037833100"
PERIODS = ("2025-09-30", "2025-12-31")
DISCLAIMER = (
    "SYNTHETIC DEMO: all manager names, positions, filing dates and prices "
    "are illustrative; the ticker/CUSIP are real identifiers only. "
    "Do not interpret the outputs as actual SEC filings, holdings or investment advice."
)


def _create_fixture(path: Path) -> None:
    """Create a tiny disposable DB using the same two tables read by the engine."""
    with duckdb.connect(str(path)) as conn:
        conn.execute("""
            CREATE TABLE institutional_holdings (
                manager_cik VARCHAR, manager_name VARCHAR, report_period DATE,
                filed_date DATE, cusip VARCHAR, ticker_if_known VARCHAR,
                value_usd DOUBLE, shares BIGINT, share_class VARCHAR,
                put_call VARCHAR, discretion VARCHAR, is_amendment INTEGER,
                source VARCHAR
            )
        """)
        conn.execute("""
            CREATE TABLE market_prices_daily (
                asset VARCHAR, date DATE, close DOUBLE, source VARCHAR
            )
        """)
        conn.executemany("INSERT INTO market_prices_daily VALUES (?, ?, ?, ?)", [
            (TICKER, PERIODS[0], 100.0, "yahoo"),  # synthetic; source label required by the engine
            (TICKER, PERIODS[1], 110.0, "yahoo"),
        ])
        rows = []

        def add(key, name, q, filed, shares, value, cls="COM", pc="",
                amendment=0, source="synthetic_demo"):
            rows.append((key, name, q, filed, CUSIP, TICKER, value, shares,
                         cls, pc, "SOLE", amendment, source))

        q3, q4 = PERIODS
        # Q3: 100 + 80 + 10 = 190 illustrative common shares.
        for key, name, shares in [("DEMO-A", "Demo Alpha", 100),
                                   ("DEMO-B", "Demo Beta", 80),
                                   ("DEMO-S", "Demo Scale", 10)]:
            add(key, name, q3, "2025-11-10", shares, shares * 100)

        # Q4: Alpha's original 130 shares are superseded by its full amendment.
        add("DEMO-A", "Demo Alpha", q4, "2026-02-10", 130, 14300)
        add("DEMO-A", "Demo Alpha", q4, "2026-02-12", 120, 13200, amendment=1)
        add("DEMO-B", "Demo Beta", q4, "2026-02-10", 50, 5500)
        add("DEMO-N", "Demo New", q4, "2026-02-10", 40, 4400)

        # Three intentionally broken conventions and one non-common position:
        # value appears 1/1000 of the synthetic price -> correct dollars, not shares.
        add("DEMO-S", "Demo Scale", q4, "2026-02-10", 20, 2.2)
        # 5 option contracts at 100 * price -> 500 share equivalents, excluded from common.
        add("DEMO-O", "Demo Options", q4, "2026-02-10", 5, 55000, pc="CALL")
        # Debt principal and a suspect $1/share common position -> excluded.
        add("DEMO-D", "Demo Debt", q4, "2026-02-10", 50, 5500, cls="BOND")
        add("DEMO-X", "Demo Suspect", q4, "2026-02-10", 70, 70)
        conn.executemany("INSERT INTO institutional_holdings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


def _html_report(metrics, changes, recon):
    """Render the result into a stand-alone human-readable HTML file."""
    m3, m4 = metrics
    cards = "".join(
        f"<div class='metric'><strong>{html.escape(value)}</strong>{html.escape(label)}</div>"
        for label, value in [
            ("Prior common shares", f"{m3['total_shares']:,}"),
            ("Latest common shares", f"{m4['total_shares']:,}"),
            ("Latest HHI", f"{m4['hhi']:.4f}"),
            ("Latest common holders", str(m4["n_holders"])),
        ]
    )
    cols = ["manager_name", "shares_from", "shares_to", "shares_change", "status"]
    display = changes[cols].sort_values("manager_name").rename(columns={
        "manager_name": "Illustrative manager", "shares_from": "Q3 shares",
        "shares_to": "Q4 shares", "shares_change": "Change", "status": "Reported status",
    })
    table = display.to_html(index=False, escape=True, border=0, float_format=lambda v: f"{v:,.0f}")
    reconciliation = pd.DataFrame([
        ("Raw long-position units", recon["long_shares"]),
        ("Less debt-principal units", -recon["debt_shares"]),
        ("Less unclassified-option units", -recon["unclass_opt_shares"]),
        ("Less unclassified units", -recon["unclass_shares"]),
        ("Less suspect units", -recon["suspect_shares"]),
        ("Less superseded filing units", -recon["vintage_drops_shares"]),
        ("Corrected common shares", recon["corrected_shares"]),
    ], columns=["Reconciliation step", "Units"]).to_html(index=False, escape=True, border=0)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>13F ownership analytics | synthetic demo</title>
<style>
body{{font:16px/1.6 system-ui,sans-serif;color:#1b3045;background:#f5f7fa;margin:0}}
main{{max-width:900px;margin:32px auto;padding:0 24px}}
h1{{line-height:1.15}} .warning{{background:#fff5d7;border-left:4px solid #b67e08;padding:14px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:20px 0}}
.metric{{background:white;padding:16px;border:1px solid #dce4ec;border-radius:6px;font-size:14px}}
.metric strong{{display:block;color:#006870;font-size:24px}}
table{{border-collapse:collapse;width:100%;background:white;font-size:14px}}
th,td{{text-align:left;padding:10px;border-bottom:1px solid #dce4ec}}th{{background:#e7eff4}}
small{{color:#42576a}}
</style></head><body><main>
<h1>13F institutional ownership analytics</h1>
<p class="warning">{html.escape(DISCLAIMER)}</p>
<p>End-to-end walkthrough of the actual snapshot, filing-vintage filtering,
normalization, reconciliation and change-comparison functions, with two synthetic quarters.</p>
<div class="grid">{cards}</div>
<h2>What changed in the sample</h2>{table}
<p><small>These are differences in reported holdings, not evidence of trades or capital flows.</small></p>
<h2>Why raw units cannot be treated as shares</h2>{reconciliation}
<p>The engine recognizes the latest Alpha amendment, corrects one value-scale error,
normalizes five option contracts to 500 share equivalents (excluded from common
shares), and excludes debt principal and the suspect common position.</p>
<p>Inputs are intentionally synthetic. This verifies the demonstrated code path,
not the completeness, accuracy or actual market ownership of the full dataset.
Filing-vintage handling in the production pipeline remains subject to its documented limitations.</p>
</main></body></html>"""


def run_demo(output_dir: str | Path = "output/demo") -> dict:
    """Run actual analytics code against synthetic fixtures and export the results."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    saved = dict(vintages._CACHE)
    try:
        with tempfile.TemporaryDirectory(prefix="13f-demo-") as temporary:
            path = Path(temporary) / "demo.duckdb"
            _create_fixture(path)
            with duckdb.connect(str(path), read_only=True) as conn:
                # Isolate the demo from production overrides and cache state.
                vintages._CACHE["overrides"] = {}
                vintages.preload(conn, PERIODS)
                snapshots = [build_ownership_snapshot(conn, TICKER, p) for p in PERIODS]
                changes = compare_quarters(conn, TICKER, *PERIODS)
                stats = vintages.universe_stats()

        metrics = [s["metrics"] for s in snapshots]
        recon = snapshots[-1]["recon"]
        expected = {
            "prior_shares": 190, "current_shares": 230,
            "current_value": 25300, "holders": 4,
            "options_equivalents": 500, "debt_units": 50,
            "suspect_units": 70, "superseded_units": 130,
            "scale_corrections": 1, "restatements": 1,
        }
        actual = {
            "prior_shares": metrics[0]["total_shares"],
            "current_shares": metrics[1]["total_shares"],
            "current_value": metrics[1]["total_value_dollars"],
            "holders": metrics[1]["n_holders"],
            "options_equivalents": metrics[1]["options_total_share_equivalents"],
            "debt_units": metrics[1]["debt_total_shares"],
            "suspect_units": metrics[1]["suspect_total_shares"],
            "superseded_units": recon["vintage_drops_shares"],
            "scale_corrections": metrics[1]["scaled_rows"],
            "restatements": stats["restatement"],
        }
        if actual != expected:
            raise RuntimeError(f"Demo reconciliation mismatch: expected {expected}, got {actual}")

        pd.concat([s["snapshot"].assign(demo_period=p) for s, p in zip(snapshots, PERIODS)],
                  ignore_index=True).to_csv(out / "common_snapshot.csv", index=False)
        changes.to_csv(out / "quarterly_changes.csv", index=False)
        pd.DataFrame([{"period": p, **s["recon"]} for p, s in zip(PERIODS, snapshots)]).to_csv(
            out / "reconciliation.csv", index=False)
        summary = {"disclaimer": DISCLAIMER, "ticker": TICKER, "periods": PERIODS,
                   "expected": expected, "actual": actual, "metrics": metrics,
                   "vintage_stats": stats}
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        (out / "report.html").write_text(_html_report(metrics, changes, recon), encoding="utf-8")
        return summary
    finally:
        vintages._CACHE.clear()
        vintages._CACHE.update(saved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="output/demo", help="Directory for demo report and CSVs")
    args = parser.parse_args()
    summary = run_demo(args.output_dir)
    print(DISCLAIMER)
    print(f"Reconciliation passed: {summary['actual']['prior_shares']} -> {summary['actual']['current_shares']} common shares.")
    print(f"Open the report: {Path(args.output_dir) / 'report.html'}")


if __name__ == "__main__":
    main()
