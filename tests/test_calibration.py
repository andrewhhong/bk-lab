import math
import random

import pytest

from bk_lab.fair import calibration as cal
from bk_lab.fair import devig


def test_log_loss_and_brier_known_values():
    probs = [[0.5, 0.3, 0.2], [0.1, 0.1, 0.8]]
    outcomes = [0, 2]
    assert math.isclose(cal.log_loss(probs, outcomes), (-math.log(0.5) - math.log(0.8)) / 2)
    b1 = 0.5**2 + 0.3**2 + 0.2**2
    b2 = 0.1**2 + 0.1**2 + 0.2**2
    assert math.isclose(cal.brier(probs, outcomes), (b1 + b2) / 2)


def test_log_loss_clips_zero_probability():
    assert math.isfinite(cal.log_loss([[1.0, 0.0]], [1]))


def test_length_mismatch_raises():
    with pytest.raises(ValueError):
        cal.log_loss([[0.5, 0.5]], [0, 1])
    with pytest.raises(ValueError):
        cal.paired_comparison([1, 2], [1])


def test_mean_se():
    m, se = cal.mean_se([1.0, 2.0, 3.0, 4.0])
    assert m == 2.5
    assert math.isclose(se, math.sqrt((1.5**2 * 2 + 0.5**2 * 2) / 3 / 4))


def test_paired_comparison_sign_and_t():
    a = [1.0, 1.1, 0.9, 1.0]
    b = [x + 0.25 for x in a]
    pc = cal.paired_comparison(a, b)
    assert math.isclose(pc.mean_diff, -0.25)
    assert pc.t < -1e6 and pc.significant  # constant difference: (near) zero variance
    same = cal.paired_comparison(a, a)
    assert same.mean_diff == 0 and same.t == 0 and not same.significant


def test_paired_comparison_noisy():
    rng = random.Random(1)
    d = [0.01 + rng.gauss(0, 0.1) for _ in range(400)]
    pc = cal.paired_comparison(d, [0.0] * 400)
    assert math.isclose(pc.t, pc.mean_diff / pc.se)
    assert 0.003 < pc.se < 0.007


def test_calibration_table_buckets_and_counts():
    preds = [0.05, 0.15, 0.15, 0.55, 0.95, 1.0]
    hits = [0, 1, 0, 1, 1, 1]
    tab = cal.calibration_table(preds, hits)
    assert sum(b.n for b in tab) == len(preds)
    by_lo = {round(b.lo, 1): b for b in tab}
    assert by_lo[0.1].n == 2 and by_lo[0.1].observed == 0.5 and math.isclose(by_lo[0.1].mean_pred, 0.15)
    assert by_lo[0.9].n == 2  # last bin is closed: 1.0 lands in it
    assert math.isclose(by_lo[0.1].se, math.sqrt(0.15 * 0.85 / 2))


def test_calibration_table_custom_keys():
    preds = [0.6, 0.4]
    tab = cal.calibration_table(preds, [1, 0], edges=(1.0, 2.0, 100.0), keys=[1.5, 2.4])
    assert [b.n for b in tab] == [1, 1]
    assert tab[0].mean_pred == 0.6


def test_calibrated_synthetic_data_is_calibrated():
    rng = random.Random(7)
    preds = [rng.random() for _ in range(20000)]
    hits = [1 if rng.random() < p else 0 for p in preds]
    for b in cal.calibration_table(preds, hits):
        assert abs(b.z) < 4


def test_flatten():
    ps, hs = cal.flatten([[0.2, 0.8], [0.6, 0.4]], [1, 0])
    assert ps == [0.2, 0.8, 0.6, 0.4]
    assert hs == [0, 1, 1, 0]


def _synthetic_markets(n, rng, margin_fn):
    """True 2-way probabilities; book prices built with a given margin rule; outcomes drawn from the truth."""
    markets, outcomes = [], []
    for _ in range(n):
        p = rng.uniform(0.06, 0.94)
        markets.append(margin_fn([p, 1 - p]))
        outcomes.append(0 if rng.random() < p else 1)
    return markets, outcomes


def test_evaluate_methods_recovers_generating_method():
    """Prices built by a multiplicative margin -> multiplicative de-vig recovers the truth exactly."""
    rng = random.Random(3)

    def mult_margin(p, s=1.05):
        return [1 / (x * s) for x in p]

    markets, outcomes = _synthetic_markets(3000, rng, mult_margin)
    res = cal.evaluate_methods(markets, outcomes, devig.METHODS)
    assert set(res) == set(devig.METHODS)
    for r in res.values():
        assert r.n == 3000 and len(r.log_losses) == 3000
        assert all(math.isclose(sum(p), 1, abs_tol=1e-9) for p in r.probs[:10])
    p0 = res["multiplicative"].probs[0][0]
    assert math.isclose(p0, (1 / markets[0][0]) / sum(1 / d for d in markets[0]))
    cmp = cal.compare_to_baseline(res)
    assert cmp["multiplicative"].mean_diff == 0
    # log loss is proper: no method should beat the true probabilities beyond noise
    for m, c in cmp.items():
        assert c.t > -3, m


def test_evaluate_methods_detects_longshot_margin():
    """Prices that load the margin on longshots (power rule) -> power beats multiplicative clearly."""
    rng = random.Random(11)

    def power_margin(p, k=0.85):  # q = p**k with k < 1 inflates longshots most
        return [1 / (x**k) for x in p]

    markets, outcomes = _synthetic_markets(20000, rng, power_margin)
    res = cal.evaluate_methods(markets, outcomes, ["multiplicative", "power"])
    pc = cal.compare_to_baseline(res)["power"]
    assert pc.mean_diff < 0 and pc.t < -2


def test_evaluate_methods_validates():
    with pytest.raises(ValueError):
        cal.evaluate_methods([], [])
    with pytest.raises(ValueError):
        cal.evaluate_methods([[1.9, 1.9]], [0, 1])
