"""M2 calibration study: which vig-removal method gives the best-calibrated fair probabilities?

Data: football-data.co.uk Pinnacle odds + results, 6 European leagues x 5 seasons (downloaded once, cached in
data/cache/football-data/). Markets: 1X2 closing, 1X2 "opening" (pre-closing snapshot), O/U 2.5 closing and
pre-closing, Asian handicap closing on half-goal lines only (binary outcome).

Writes data/results/devig_calibration.{json,md}. Usage:  uv run python scripts/calibrate_devig.py [--offline]
"""

from __future__ import annotations

import argparse
import itertools
import json
import logging
import math
from collections import defaultdict
from pathlib import Path

from bk_lab.backtest import football_data as fd
from bk_lab.config import ROOT
from bk_lab.fair import calibration as cal
from bk_lab.fair import devig

log = logging.getLogger("calibrate_devig")
OUT_DIR = ROOT / "data" / "results"
METHODS = devig.METHODS
BASE = "multiplicative"
ODDS_EDGES = (1.0, 1.3, 1.6, 2.0, 2.5, 3.5, 5.0, 8.0, 12.0, 1000.0)


def market_sets(matches: list[fd.Match]) -> dict[str, tuple[list[fd.Match], list[list[float]], list[int]]]:
    sets: dict[str, tuple[list, list, list]] = {}

    def add(name, keep, prices, outcome):
        ms = [m for m in matches if keep(m)]
        sets[name] = (ms, [list(prices(m)) for m in ms], [outcome(m) for m in ms])

    add("1x2_close", lambda m: m.close_1x2 is not None, lambda m: m.close_1x2, lambda m: m.result_index)
    add("1x2_open", lambda m: m.open_1x2 is not None, lambda m: m.open_1x2, lambda m: m.result_index)
    add("ou25_close", lambda m: m.close_ou25 is not None, lambda m: m.close_ou25,
        lambda m: 0 if m.over25 else 1)
    add("ou25_open", lambda m: m.open_ou25 is not None, lambda m: m.open_ou25, lambda m: 0 if m.over25 else 1)
    add("ah_half_close", lambda m: m.ah_outcome() is not None, lambda m: m.close_ah[1:],
        lambda m: m.ah_outcome())
    return sets


def fmt_t(t: float) -> str:
    return "n/a" if not math.isfinite(t) else f"{t:+.2f}"


def summarise(name, markets, outcomes):
    res = cal.evaluate_methods(markets, outcomes, METHODS)
    cmp = cal.compare_to_baseline(res, BASE)
    ranked = sorted(METHODS, key=lambda m: res[m].log_loss)
    best, second = ranked[0], ranked[1]
    best_vs_second = cal.paired_comparison(res[best].log_losses, res[second].log_losses)
    return res, cmp, ranked, best_vs_second


def odds_bucket_table(markets, outcomes, res, best):
    """Favourite-longshot view: per selection, bucket by decimal odds; compare raw implied, multiplicative,
    best-method fair prob and observed rate; flat-stake ROI at the book's price."""
    rows = []
    sel = []  # (decimal, raw implied, mult p, best p, hit)
    for i, (d, o) in enumerate(zip(markets, outcomes, strict=True)):
        for k, bk in enumerate(d):
            sel.append((bk, 1 / bk, res[BASE].probs[i][k], res[best].probs[i][k], 1 if k == o else 0))
    for lo, hi in itertools.pairwise(ODDS_EDGES):
        b = [s for s in sel if lo <= s[0] < hi]
        if not b:
            continue
        n = len(b)
        obs = sum(s[4] for s in b) / n
        mult = sum(s[2] for s in b) / n
        roi = sum(s[4] * s[0] - 1 for s in b) / n
        roi_se = cal.mean_se([s[4] * s[0] - 1 for s in b])[1]
        rows.append({
            "odds_lo": lo, "odds_hi": hi, "n": n,
            "raw_implied": sum(s[1] for s in b) / n, "mult": mult, "best": sum(s[3] for s in b) / n,
            "observed": obs, "se": math.sqrt(mult * (1 - mult) / n),
            "z_vs_mult": (obs - mult) / math.sqrt(mult * (1 - mult) / n),
            "roi": roi, "roi_se": roi_se,
        })
    return rows


def per_group(ms, res, best, key):
    groups = defaultdict(list)
    for i, m in enumerate(ms):
        groups[key(m)].append(i)
    out = {}
    for g, idx in sorted(groups.items()):
        a = [res[best].log_losses[i] for i in idx]
        b = [res[BASE].log_losses[i] for i in idx]
        pc = cal.paired_comparison(a, b)
        out[g] = {"n": pc.n, "mean_diff": pc.mean_diff, "t": pc.t}
    return out


def open_vs_close(matches, open_attr, close_attr, outcome, method):
    ms = [m for m in matches if getattr(m, open_attr) is not None and getattr(m, close_attr) is not None]
    ys = [outcome(m) for m in ms]
    lo = cal.log_losses([devig.devig(getattr(m, open_attr), method) for m in ms], ys)
    lc = cal.log_losses([devig.devig(getattr(m, close_attr), method) for m in ms], ys)
    pc = cal.paired_comparison(lc, lo)
    return {"n": pc.n, "method": method, "ll_open": sum(lo) / len(lo), "ll_close": sum(lc) / len(lc),
            "mean_diff_close_minus_open": pc.mean_diff, "se": pc.se, "t": pc.t}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="use only cached files")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    matches, stats = fd.load_all(download_missing=not args.offline)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out: dict = {
        "data": {"matches": len(matches), "rows": stats.rows, "skipped_no_result": stats.skipped_no_result,
                 "missing": dict(stats.missing), "invalid": dict(stats.invalid),
                 "leagues": list(fd.LEAGUES), "seasons": list(fd.SEASONS)},
        "markets": {},
    }
    md: list[str] = [(f"# devig calibration results (generated)\n\nMatches parsed: {len(matches)}; "
                     f"missing odds by market: {dict(stats.missing)}; invalid: {dict(stats.invalid)}\n")]

    for name, (ms, markets, outcomes) in market_sets(matches).items():
        res, cmp, ranked, bvs = summarise(name, markets, outcomes)
        best = ranked[0]
        probs_best, hits = cal.flatten(res[best].probs, outcomes)
        table = cal.calibration_table(probs_best, hits)
        flb = odds_bucket_table(markets, outcomes, res, best)
        booksum = sum(sum(1 / x for x in d) for d in markets) / len(markets)
        entry = {
            "n": len(ms), "mean_booksum": booksum, "ranked": ranked, "best": best,
            "methods": {m: {"log_loss": res[m].log_loss, "brier": res[m].brier,
                            "diff_vs_mult": cmp[m].mean_diff, "se": cmp[m].se, "t": cmp[m].t} for m in METHODS},
            "best_vs_second": {"second": ranked[1], "mean_diff": bvs.mean_diff, "se": bvs.se, "t": bvs.t},
            "calibration_best": [b.__dict__ | {"z": b.z} for b in table],
            "odds_buckets": flb,
            "best_vs_mult_by_league": per_group(ms, res, best, lambda m: m.league),
            "best_vs_mult_by_season": per_group(ms, res, best, lambda m: m.season),
        }
        if len(markets[0]) == 3:
            by_outcome = {}
            for k, lab in enumerate("HDA"):
                for m in (BASE, best):
                    p = sum(pr[k] for pr in res[m].probs) / len(ms)
                    by_outcome.setdefault(lab, {})[m] = p
                by_outcome[lab]["observed"] = sum(1 for o in outcomes if o == k) / len(ms)
            entry["by_outcome"] = by_outcome
        out["markets"][name] = entry

        md.append(f"\n## {name}  (N = {len(ms)}, mean booksum {booksum:.4f})\n")
        md.append("| method | log loss | Brier | diff vs mult (x1e4) | SE (x1e4) | t |\n|---|---|---|---|---|---|")
        for m in ranked:
            c = cmp[m]
            md.append(f"| {m} | {res[m].log_loss:.5f} | {res[m].brier:.5f} | {c.mean_diff * 1e4:+.2f} | "
                      f"{c.se * 1e4:.2f} | {fmt_t(c.t)} |")
        md.append(f"\nBest {best} vs second {ranked[1]}: diff {bvs.mean_diff * 1e4:+.2f}e-4, t {fmt_t(bvs.t)}\n")
        md.append(f"\nCalibration ({best}, all selections):\n\n| bin | n | mean pred | observed | SE | z |\n"
                  "|---|---|---|---|---|---|")
        for b in table:
            md.append(f"| {b.lo:.1f}-{b.hi:.1f} | {b.n} | {b.mean_pred:.4f} | {b.observed:.4f} | {b.se:.4f} | "
                      f"{b.z:+.2f} |")
        md.append(f"\nOdds buckets (favourite-longshot):\n\n| odds | n | raw 1/d | mult | {best} | observed | "
                  "z vs mult | flat ROI | ROI SE |\n|---|---|---|---|---|---|---|---|---|")
        for r in flb:
            md.append(f"| {r['odds_lo']:g}-{r['odds_hi']:g} | {r['n']} | {r['raw_implied']:.4f} | "
                      f"{r['mult']:.4f} | {r['best']:.4f} | {r['observed']:.4f} | {r['z_vs_mult']:+.2f} | "
                      f"{r['roi'] * 100:+.1f}% | {r['roi_se'] * 100:.1f}% |")
        md.append(f"\n{best} vs mult by league: " + ", ".join(
            f"{g} {v['mean_diff'] * 1e4:+.1f}e-4 (t {fmt_t(v['t'])}, n {v['n']})"
            for g, v in entry["best_vs_mult_by_league"].items()))
        md.append(f"\n{best} vs mult by season: " + ", ".join(
            f"{g} {v['mean_diff'] * 1e4:+.1f}e-4 (t {fmt_t(v['t'])}, n {v['n']})"
            for g, v in entry["best_vs_mult_by_season"].items()))
        if "by_outcome" in entry:
            md.append("\nMean prob by outcome: " + json.dumps(entry["by_outcome"]))
        log.info("%s: N=%d best=%s t_vs_mult=%s", name, len(ms), best, fmt_t(cmp[best].t))

    md.append("\n## Opening vs closing (same matches, paired)\n")
    md.append("| market | method | N | LL open | LL close | close - open (x1e4) | SE (x1e4) | t |\n"
              "|---|---|---|---|---|---|---|---|")
    ovc = {}
    for label, oa, ca, outc in (("1x2", "open_1x2", "close_1x2", lambda m: m.result_index),
                                ("ou25", "open_ou25", "close_ou25", lambda m: 0 if m.over25 else 1)):
        for method in dict.fromkeys((BASE, out["markets"][f"{label}_close"]["best"])):
            r = open_vs_close(matches, oa, ca, outc, method)
            ovc[f"{label}:{method}"] = r
            md.append(f"| {label} | {method} | {r['n']} | {r['ll_open']:.5f} | {r['ll_close']:.5f} | "
                      f"{r['mean_diff_close_minus_open'] * 1e4:+.2f} | {r['se'] * 1e4:.2f} | {fmt_t(r['t'])} |")
    out["open_vs_close"] = ovc

    (OUT_DIR / "devig_calibration.json").write_text(json.dumps(out, indent=2, default=str))
    Path(OUT_DIR / "devig_calibration.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
