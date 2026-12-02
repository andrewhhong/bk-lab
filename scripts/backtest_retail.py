"""Reproduce docs/research/backtest-retail-vs-sharp.md (football-data.co.uk; downloads once, cached).

    uv run python scripts/backtest_retail.py [--offline]
"""

import argparse
import statistics
import sys

from bk_lab.backtest import retail_vs_sharp as r


def row(label, opps):
    s = r.summarize(opps)
    if not s["n"]:
        return f"| {label} | 0 | | | | | | |"
    return (f"| {label} | {s['n']} | {s['mean_edge_flagged']:+.2%} | {s['mean_clv']:+.2%} | "
            f"{s['t_clv_clustered'] or 0:.2f} | {s['beat_close']:.1%} | {s['roi_flat']:+.1%} | {s['t_roi']:.2f} |")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args(argv)
    allo = r.load(min_edge=-1, offline=a.offline)
    hdr = "| subset | n | mean flagged edge | mean CLV | t (clustered) | beat close | flat ROI | t ROI |\n|---|---|---|---|---|---|---|---|"
    print(f"Retail prices evaluated: {len(allo)}\n\n### By threshold\n{hdr}")
    for thr in (0.0, 0.01, 0.02, 0.03, 0.05):
        print(row(f"edge >= {thr:.0%}", [o for o in allo if o.edge >= thr]))
    print(row("all retail prices (no filter)", allo))
    print(f"\n### Edge >= 2% by odds band\n{hdr}")
    for lo, hi in ((1, 2.0), (2.0, 3.0), (3.0, 5.0), (5.0, 1000)):
        print(row(f"odds ({lo}, {hi}]", [o for o in allo if lo < o.d_taken <= hi and o.edge >= 0.02]))
    print(f"\n### Edge >= 2% by market x book\n{hdr}")
    for m in ("1x2", "ou25"):
        for b in r.BOOKS:
            sel = [o for o in allo if o.market == m and o.book == b and o.edge >= 0.02]
            if sel:
                print(row(f"{m} {b}", sel))
    print("\n### CLV bucket -> realized ROI (all retail prices, odds <= 3.0)\n"
          "| CLV bucket | n | mean CLV | realized ROI | 95% CI |\n|---|---|---|---|---|")
    base = [o for o in allo if o.d_taken <= 3.0]
    for lo, hi in ((-1, -0.08), (-0.08, -0.04), (-0.04, 0), (0, 0.03), (0.03, 1)):
        g = [o for o in base if lo <= o.clv < hi]
        pnl = [(o.d_taken - 1) if o.won else -1 for o in g]
        m, se = statistics.fmean(pnl), statistics.stdev(pnl) / len(pnl) ** 0.5
        print(f"| [{lo:+.2f}, {hi:+.2f}) | {len(g)} | {statistics.fmean(o.clv for o in g):+.1%} | {m:+.1%} | ±{1.96 * se:.1%} |")


if __name__ == "__main__":
    sys.exit(main())
