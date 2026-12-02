import math

import pytest

from bk_lab import odds
from bk_lab.fair import devig

ALL = devig.METHODS


@pytest.mark.parametrize("method", ALL)
def test_symmetric_market_is_fifty_fifty(method):
    d = odds.american_to_decimal(-110)
    p = devig.devig([d, d], method)
    assert all(math.isclose(x, 0.5, abs_tol=1e-9) for x in p)


@pytest.mark.parametrize("method", ALL)
@pytest.mark.parametrize("prices", [[1.25, 4.0], [1.5, 2.6], [2.1, 3.4, 3.6], [1.1, 11.0, 21.0], [3.0, 3.0, 3.0]])
def test_sums_to_one_and_preserves_order(method, prices):
    p = devig.devig(prices, method)
    assert math.isclose(sum(p), 1, abs_tol=1e-9)
    assert all(0 < x < 1 for x in p)
    order = sorted(range(len(prices)), key=lambda i: prices[i])
    assert all(p[order[i]] >= p[order[i + 1]] - 1e-12 for i in range(len(order) - 1))
    # every method removes margin: fair prob <= raw implied prob
    assert all(x <= 1 / d + 1e-9 for x, d in zip(p, prices, strict=True))


def test_favourite_longshot_ordering():
    """Power/Shin/odds-ratio take more margin off the longshot than multiplicative does."""
    prices = [1.2, 4.8]
    mult = devig.multiplicative(prices)[1]
    for m in ("power", "shin", "odds_ratio"):
        assert devig.devig(prices, m)[1] < mult
    assert devig.additive(prices)[1] < mult


def test_known_values():
    # Hand-computed: -200/+170 -> q = .6667, .3704; S = 1.0370
    p = devig.multiplicative([1.5, 2.7])
    assert math.isclose(p[0], (1 / 1.5) / (1 / 1.5 + 1 / 2.7))
    # power: k solves q1^k + q2^k = 1
    pw = devig.power([1.5, 2.7])
    k = math.log(pw[0]) / math.log(1 / 1.5)
    assert math.isclose((1 / 2.7) ** k, pw[1], rel_tol=1e-9)


def test_no_margin_passthrough():
    p = devig.shin([2.0, 2.0])
    assert p == [0.5, 0.5]
    assert devig.shin_z([2.0, 2.0]) == 0.0
    assert 0 < devig.shin_z([1.9, 1.9]) < 0.1


def test_invalid_inputs():
    with pytest.raises(ValueError):
        devig.devig([1.9], "power")
    with pytest.raises(ValueError):
        devig.devig([1.9, 0.9], "power")
    with pytest.raises(ValueError):
        devig.devig([1.9, 1.9], "nope")


# Vectors from docs/research/vig-removal.md (hand/closed-form computed; odds-ratio c=1.17 matches Buchdahl)
@pytest.mark.parametrize("method,prices,expected,tol", [
    ("multiplicative", [1.30, 3.90], [0.75, 0.25], 1e-4),
    ("additive", [1.30, 3.90], [0.75641, 0.24359], 1e-4),
    ("shin", [1.30, 3.90], [0.75641, 0.24359], 1e-4),  # Shin == additive for 2-way
    ("power", [1.30, 3.90], [0.75968, 0.24032], 1e-4),
    ("odds_ratio", [1.30, 3.90], [0.7566, 0.2434], 1e-4),
    ("power", [1.87, 1.95], [0.5112, 0.4888], 1e-4),
    ("odds_ratio", [1.44, 4.42, 6.25], [0.6601, 0.1999, 0.1400], 1e-4),
])
def test_published_vectors(method, prices, expected, tol):
    p = devig.devig(prices, method)
    assert all(abs(a - b) < tol for a, b in zip(p, expected, strict=True)), p


def test_shin_z_and_three_way_fair_odds():
    assert abs(devig.shin_z([1.30, 3.90]) - 0.025870) < 1e-5
    assert abs(devig.shin_z([1.44, 4.42, 6.25]) - 0.04125) < 1e-4
    fair = [1 / p for p in devig.shin([1.44, 4.42, 6.25])]
    assert all(abs(a - b) < 2e-3 for a, b in zip(fair, [1.513, 4.956, 7.292], strict=True))
    fair = [1 / p for p in devig.power([1.44, 4.42, 6.25])]
    assert all(abs(a - b) < 2e-3 for a, b in zip(fair, [1.492, 5.107, 7.468], strict=True))
