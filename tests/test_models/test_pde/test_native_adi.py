"""Native sweeps must preserve the public ADI result and its diagnostics."""
from dataclasses import replace
import os

import pytest

from trellis import _native
from trellis.models.pde import heston_adi as adi
from .test_heston_adi import (
    HestonOptionSpec, _high_vol_of_vol_market_state, _legacy_alias_market_state, _market_state,
)


@pytest.fixture
def backend(monkeypatch):
    if os.environ.get("TRELLIS_BUILD_NATIVE") == "1":
        assert _native.adi is not None
    monkeypatch.setenv("TRELLIS_DISABLE_NATIVE", "0")
    return _native.adi


@pytest.mark.parametrize("market,kind,config", [
    (_market_state, "call", adi.HestonAdiPDEConfig()),
    (_legacy_alias_market_state, "put", adi.HestonAdiPDEConfig(29, 17, 43, reference_method="cos")),
    (_high_vol_of_vol_market_state, "call", adi.HestonAdiPDEConfig(64, 28, 80, reference_method="fft")),
    (_market_state, "put", adi.HestonAdiPDEConfig(2, 4, 0, theta=-1.)),
    (_market_state, "put", adi.HestonAdiPDEConfig(15, 33, 25, theta=1.2)),
])
def test_matched_adi(backend, monkeypatch, market, kind, config):
    spec = HestonOptionSpec(option_type=kind, strike=103., notional=2.5)
    state = market()
    with monkeypatch.context() as patch:
        patch.setenv("TRELLIS_DISABLE_NATIVE", "1")
        ref = adi.price_heston_option_adi_pde_result(state, spec, config=config)
    if backend:
        monkeypatch.setattr(adi, "thomas_solve", lambda *a: pytest.fail("scalar solver called"))
    result = adi.price_heston_option_adi_pde_result(state, spec, config=config)
    assert result.price == pytest.approx(ref.price, abs=1e-11, rel=1e-12)
    assert result.raw_adi_price == result.price
    if ref.reference_price is not None:
        assert result.reference_relative_error == pytest.approx(ref.reference_relative_error, abs=1e-11)
    assert replace(result, price=ref.price, raw_adi_price=ref.raw_adi_price,
                   reference_relative_error=ref.reference_relative_error) == ref


def test_spot_bumps_and_missing_module(backend, monkeypatch):
    config = adi.HestonAdiPDEConfig(35, 22, 45)
    def bumps():
        def price(s):
            return adi.price_heston_option_adi_pde_result(
                replace(_market_state(), spot=s), HestonOptionSpec(spot=s), config=config).price
        lo, mid, hi = map(price, [99., 100., 101.])
        return (hi-lo)/2, hi-2*mid+lo
    native = bumps()
    monkeypatch.setattr(_native, "adi", None)
    assert bumps() == pytest.approx(native, rel=0, abs=1e-10)


def test_expiry_and_invalid_method(backend, monkeypatch):
    state = _market_state()
    if backend:
        with monkeypatch.context() as patch:
            patch.setattr(backend, "advance", lambda *a: pytest.fail("expired"))
            assert adi.price_heston_option_adi_pde_result(
                state, HestonOptionSpec(expiry_date=state.as_of, strike=90.)).price == 10.
    with pytest.raises(ValueError):
        adi.price_heston_option_adi_pde_result(
            state, HestonOptionSpec(), config=adi.HestonAdiPDEConfig(6, 7, 1, reference_method="unknown"))


def test_incompatible_arrays(backend):
    if backend:
        grid = adi.raw_np.linspace(0., 1., 7)
        values = adi.raw_np.zeros((7, 7))
        for bad in (values[:-1], values.astype("float32"), values.T):
            with pytest.raises(ValueError):
                backend.advance(grid, grid, bad, values[:, :2].copy(), .1, .05, .03, 2., .04, .3, -.6)


def test_entire_grid_and_boundaries(backend):
    if backend:
        r = adi.resolve_heston_adi_pde_inputs(_market_state(), HestonOptionSpec(option_type="put"))
        p = r.runtime_binding.process
        s = adi.raw_np.linspace(0., 350., 31)
        v = adi.raw_np.linspace(0., .35, 12)
        initial = adi.raw_np.maximum(r.strike-s[:, None], 0.) * adi.raw_np.ones((1, len(v)))
        dt = 1./17
        edges = adi.raw_np.array([adi._spot_boundary_values(s, t*dt, r) for t in range(1, 18)])
        expected = adi._advance_reference(initial, s, v, r, 17, dt, .6)
        data = backend.advance(s, v, initial, edges, dt, .6*dt, r.rate, p.kappa, p.theta, p.xi, p.rho)
        actual = adi.raw_np.frombuffer(data).reshape(initial.shape)
        adi.raw_np.testing.assert_allclose(actual, expected, atol=1e-11, rtol=1e-12)


def test_native_decline_runs_reference(backend, monkeypatch):
    if backend:
        state = _market_state()
        config = adi.HestonAdiPDEConfig(17, 9, 12)
        spec = HestonOptionSpec()
        native = adi.price_heston_option_adi_pde_result(state, spec, config=config)
        monkeypatch.setattr(backend, "advance", lambda *args: None)
        result = adi.price_heston_option_adi_pde_result(state, spec, config=config)
        assert result.price == pytest.approx(native.price, rel=0, abs=1e-11)
