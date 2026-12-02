import math

import pytest

from bk_lab import odds


@pytest.mark.parametrize("am,dec", [(150, 2.5), (-200, 1.5), (100, 2.0), (-100, 2.0), (-110, 1 + 100 / 110)])
def test_american_decimal_roundtrip(am, dec):
    assert math.isclose(odds.american_to_decimal(am), dec)
    assert math.isclose(odds.american_to_decimal(odds.decimal_to_american(dec)), dec)


def test_invalid():
    with pytest.raises(ValueError):
        odds.american_to_decimal(50)
    with pytest.raises(ValueError):
        odds.decimal_to_prob(1.0)
    with pytest.raises(ValueError):
        odds.prob_to_decimal(1.2)


def test_overround_standard_juice():
    d = odds.american_to_decimal(-110)
    assert math.isclose(odds.overround([d, d]), 2 * 110 / 210 - 1)  # ~4.76%


def test_ev():
    assert math.isclose(odds.ev(0.5, 2.1), 0.05)
    assert odds.ev(0.5, 1.9) < 0
