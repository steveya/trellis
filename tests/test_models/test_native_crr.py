"""Compare the two eligible CRR routes with the generic callback implementation."""

from dataclasses import replace
from datetime import date
import os
from types import SimpleNamespace

import pytest

from trellis import _native
from trellis.core.market_state import MarketState
from trellis.curves.yield_curve import YieldCurve
from trellis.models import equity_option_tree as eq
from trellis.models.trees import algebra
from trellis.models.vol_surface import FlatVol

SPEC = SimpleNamespace(spot=100., strike=100., expiry_date=date(2025, 11, 15),
                       exercise_style="american", option_type="put")
MARKET = MarketState(settlement=None, as_of=date(2024, 11, 15), discount=YieldCurve.flat(.05), vol_surface=FlatVol(.2))


@pytest.fixture
def backend(monkeypatch):
    if os.getenv("TRELLIS_BUILD_NATIVE") == "1":
        assert _native.crr is not None
    monkeypatch.setenv("TRELLIS_DISABLE_NATIVE", "0")
    return _native.crr


def build(n=29):
    return eq.build_vanilla_equity_lattice(spot=100., rate=.05, sigma=.2, maturity=1., n_steps=n)


def contract():
    return eq.compile_vanilla_equity_contract_spec(strike=100., option_type="put", exercise_style="american")


@pytest.mark.parametrize("n,rate,vol,spot", [(1, .01, .2, 100.), (15, -.01, .5, 89.),
                                           (64, .04, .1, 123.), (500, .05, .2, 100.)])
def test_compact_and_dense(backend, monkeypatch, n, rate, vol, spot):
    market = replace(MARKET, discount=YieldCurve.flat(rate), vol_surface=FlatVol(vol))
    spec = SimpleNamespace(**{**vars(SPEC), "spot": spot})
    lat = eq.build_vanilla_equity_lattice(spot=spot, rate=rate, sigma=vol, maturity=1., n_steps=n)
    expected = algebra.value_on_lattice(lat, contract()).root_value
    assert algebra.price_on_lattice(lat, contract()) == pytest.approx(expected, rel=0, abs=1e-11)
    if backend:
        assert lat._lattice_last_pricing_path == "fast_obstacle_cpp"
        monkeypatch.setattr(eq, "build_vanilla_equity_lattice", lambda **kw: pytest.fail("dense build"))
    assert eq.price_vanilla_equity_option_tree(market, spec, n_steps=n) == pytest.approx(expected, rel=0, abs=1e-11)


def test_bumps_and_disable(backend, monkeypatch):
    def bumps():
        def price(s=100., v=.2):
            return eq.price_vanilla_equity_option_tree(
                replace(MARKET, vol_surface=FlatVol(v)),
                SimpleNamespace(**{**vars(SPEC), "spot": s}), n_steps=83)
        return ((price(101)-price(99))/2, price(101)-2*price()+price(99),
                (price(v=.201)-price(v=.199))/.002)
    actual = bumps()
    monkeypatch.setenv("TRELLIS_DISABLE_NATIVE", "1")
    assert bumps() == pytest.approx(actual, rel=0, abs=1e-9)
    lat = build()
    algebra.price_on_lattice(lat, contract())
    assert lat._lattice_last_pricing_path != "fast_obstacle_cpp"


def test_prebuilt_respects_mutations_and_schedules(backend):
    lat = build()
    c = contract()
    lat.set_probabilities(0, 0, [.2, .8])
    lat.set_discount(0, 0, .8)
    lat.set_state(1, 0, 50.)
    for case in (c, replace(c, control=replace(c.control, exercise_steps=(2, 5))),
                 replace(c, control=replace(c.control, exercise_value_fn=lambda *args: 70.)),
                 replace(c, claim=replace(c.claim, node_cashflow_fn=lambda *args: .5))):
        expected = algebra.value_on_lattice(lat, case).root_value
        assert algebra.price_on_lattice(lat, case) == pytest.approx(expected, rel=0, abs=1e-11)
        if case is not c:
            assert lat._lattice_last_pricing_path != "fast_obstacle_cpp"


def test_restrictions(backend, monkeypatch):
    if backend:
        def forbidden(*args):
            pytest.fail("ineligible native dispatch")
        monkeypatch.setattr(backend, "compact", forbidden)
        monkeypatch.setattr(backend, "dense", forbidden)
    for field, value in [("option_type", "call"), ("exercise_style", "bermudan"),
                         ("exercise_style", "european"), ("expiry_date", MARKET.as_of)]:
        spec = SimpleNamespace(**{**vars(SPEC), field: value})
        assert eq.price_vanilla_equity_option_tree(MARKET, spec, n_steps=15) >= 0.
    assert eq.price_vanilla_equity_option_tree(MARKET, SPEC, model="jr", n_steps=15) > 0.
    with pytest.raises(KeyError):
        eq.price_vanilla_equity_option_tree(MARKET, SPEC, model="unknown")


def test_buffer_validation(backend):
    if backend:
        a = build()._discounts
        for bad in (a.astype("float32"), a[::2], a[:, 0], a[:-1].copy()):
            with pytest.raises(ValueError):
                backend.dense(100., a, bad, a)
        with pytest.raises(ValueError):
            backend.compact(100., .5, .99, a[0], a[1, 1:])


def test_missing_extension(monkeypatch):
    monkeypatch.setattr(_native, "crr", None)
    lat = build()
    expected = algebra.value_on_lattice(lat, contract()).root_value
    assert eq.price_vanilla_equity_option_tree(MARKET, SPEC, n_steps=29) == pytest.approx(expected)
    assert algebra.price_on_lattice(lat, contract()) == pytest.approx(expected)
    assert lat._lattice_last_pricing_path != "fast_obstacle_cpp"


def test_nonterminal_nan_propagates(backend):
    from math import isnan
    lat = build(3)
    lat.set_state(1, 0, float("nan"))
    assert isnan(algebra.value_on_lattice(lat, contract()).root_value)
    assert isnan(algebra.price_on_lattice(lat, contract()))


def test_replaced_calibration_is_used(backend, monkeypatch):
    original = algebra.CALIBRATION_STRATEGIES["none"]

    class CustomDiscount:
        def calibrate(self, *args, **kwargs):
            result = original.calibrate(*args, **kwargs)
            result.lattice.set_discount(0, 0, 0.)
            return result

    monkeypatch.setitem(algebra.CALIBRATION_STRATEGIES, "none", CustomDiscount())
    assert eq.price_vanilla_equity_option_tree(MARKET, SPEC, n_steps=29) == 0.
