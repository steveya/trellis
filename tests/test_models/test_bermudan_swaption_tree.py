from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from trellis.core.market_state import MarketState
from trellis.core.types import DayCountConvention, Frequency
from trellis.curves.yield_curve import YieldCurve
from trellis.models.bermudan_swaption_tree import (
    BermudanSwaptionTreeSpec,
    build_bermudan_swaption_coupon_map,
    build_bermudan_swaption_lattice,
    compile_bermudan_swaption_contract_spec,
    price_bermudan_swaption_on_lattice,
    price_bermudan_swaption_tree,
    resolve_bermudan_swaption_tree_inputs,
)
from trellis.models.vol_surface import FlatVol


SETTLE = date(2024, 11, 15)


class _Spec:
    def __init__(
        self,
        *,
        notional: float = 100.0,
        strike: float = 0.05,
        exercise_dates: tuple[date, ...] = (
            date(2025, 11, 15),
            date(2026, 11, 15),
            date(2027, 11, 15),
            date(2028, 11, 15),
            date(2029, 11, 15),
        ),
        swap_end: date = date(2030, 11, 15),
        is_payer: bool = True,
    ) -> None:
        from trellis.core.types import DayCountConvention, Frequency

        self.notional = notional
        self.strike = strike
        self.exercise_dates = exercise_dates
        self.swap_end = swap_end
        self.swap_frequency = Frequency.SEMI_ANNUAL
        self.day_count = DayCountConvention.ACT_360
        self.rate_index = None
        self.is_payer = is_payer


def _market_state(vol: float = 0.20) -> MarketState:
    return MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=YieldCurve.flat(0.05, max_tenor=31.0),
        vol_surface=FlatVol(vol),
    )


def test_price_bermudan_swaption_tree_matches_task_reference():
    from tests.test_tasks.test_t04_bermudan_swaption import (
        EXERCISE_YEARS,
        FIXED_RATE,
        HW_A,
        NOTIONAL,
        T_SWAP_TENOR,
        _price_bermudan_swaption_on_tree,
    )

    market_state = _market_state()
    spec = _Spec(notional=NOTIONAL, strike=FIXED_RATE)
    lattice = build_bermudan_swaption_lattice(
        market_state,
        spec,
        model="hull_white",
        mean_reversion=HW_A,
        n_steps=200,
    )
    helper_price = price_bermudan_swaption_on_lattice(
        lattice,
        spec=spec,
        settlement=SETTLE,
    )
    reference_price = _price_bermudan_swaption_on_tree(
        lattice,
        EXERCISE_YEARS,
        T_SWAP_TENOR,
        FIXED_RATE,
        NOTIONAL,
    )
    assert abs(helper_price - reference_price) / max(reference_price, 1e-6) < 1e-9


def test_price_bermudan_swaption_tree_monotone_in_exercise_rights():
    market_state = _market_state()
    fewer = _Spec(exercise_dates=(date(2027, 11, 15), date(2029, 11, 15)))
    more = _Spec()

    price_fewer = price_bermudan_swaption_tree(market_state, fewer, model="hull_white")
    price_more = price_bermudan_swaption_tree(market_state, more, model="hull_white")

    assert price_more >= price_fewer


def test_price_bermudan_swaption_tree_receiver_is_non_negative():
    market_state = _market_state()
    receiver = _Spec(is_payer=False)

    price = price_bermudan_swaption_tree(market_state, receiver, model="hull_white")

    assert price >= 0.0


def test_compile_bermudan_swaption_contract_spec_matches_helper_price():
    market_state = _market_state()
    spec = _Spec()
    lattice = build_bermudan_swaption_lattice(
        market_state,
        spec,
        model="hull_white",
        n_steps=120,
    )
    contract = compile_bermudan_swaption_contract_spec(
        lattice,
        spec=spec,
        settlement=market_state.settlement,
    )

    assert price_bermudan_swaption_on_lattice(
        lattice,
        spec=spec,
        settlement=market_state.settlement,
    ) == price_bermudan_swaption_on_lattice(
        lattice,
        contract_spec=contract,
    )


def test_resolved_bermudan_swaption_tree_inputs_retain_mean_reversion():
    resolved = resolve_bermudan_swaption_tree_inputs(
        _market_state(),
        _Spec(),
        model="hull_white",
        mean_reversion=0.0375,
        sigma=0.0125,
        n_steps=144,
    )

    assert resolved.mean_reversion == pytest.approx(0.0375)
    assert resolved.sigma == pytest.approx(0.0125)
    assert resolved.n_steps == 144


def test_distinct_model_clock_drives_tree_horizon_exercise_and_coupon_steps():
    # The legacy tree quantizes to regular schedule periods. Long dated,
    # regular dates expose clock differences that rounding hides for T73.
    # This checks timing, not general ACT/360 coupon-amount support.
    market_state = MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=YieldCurve.flat(0.04, max_tenor=60.0),
        vol_surface=FlatVol(0.20),
    )
    spec = BermudanSwaptionTreeSpec(
        notional=100.0,
        strike=0.05,
        exercise_dates=(date(2064, 11, 15), date(2065, 11, 15)),
        swap_end=date(2074, 11, 15),
        swap_frequency=Frequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_360,
        model_time_day_count=DayCountConvention.THIRTY_360,
    )
    controls = {"mean_reversion": 0.05, "sigma": 0.01, "n_steps": 204}

    resolved = resolve_bermudan_swaption_tree_inputs(market_state, spec, **controls)
    lattice = build_bermudan_swaption_lattice(market_state, spec, **controls)
    contract = compile_bermudan_swaption_contract_spec(
        lattice, spec=spec, settlement=SETTLE
    )
    coupons = build_bermudan_swaption_coupon_map(
        spec,
        settlement=SETTLE,
        swap_start=spec.exercise_dates[0],
        dt=lattice.dt,
        n_steps=lattice.n_steps,
    )

    assert resolved.option_horizon == pytest.approx(41.0)
    assert resolved.tree_horizon == pytest.approx(51.0)
    assert lattice.dt == pytest.approx(0.25)
    assert contract.control.exercise_steps == (160, 164)
    assert tuple(coupons) == tuple(range(162, 201, 2))
    assert min(coupons) * lattice.dt == pytest.approx(40.5)
    assert max(coupons) * lattice.dt == pytest.approx(50.0)


def test_explicit_act365_maps_dated_coupons_and_principal_without_step_drift():
    start = date(2025, 2, 15)
    end = date(2026, 2, 15)
    spec = BermudanSwaptionTreeSpec(
        notional=100, strike=0.05, exercise_dates=(start,), swap_end=end,
        swap_frequency=Frequency.SEMI_ANNUAL, day_count=DayCountConvention.ACT_360,
        model_time_day_count=DayCountConvention.ACT_365,
    )
    middle = date(2025, 8, 15)
    days = (end - SETTLE).days
    coupons = build_bermudan_swaption_coupon_map(
        spec, settlement=SETTLE, swap_start=start, dt=1 / 365, n_steps=days,
    )
    assert coupons == pytest.approx({
        (middle - SETTLE).days: 5 * (middle - start).days / 360,
        days: 5 * (end - middle).days / 360,
    })
    lattice = build_bermudan_swaption_lattice(
        _market_state(), spec, n_steps=31, mean_reversion=0.05, sigma=0.01,
    )
    assert lattice.dt == pytest.approx(days / 365 / 31)
    contract = compile_bermudan_swaption_contract_spec(lattice, spec=spec, settlement=SETTLE)
    assert contract.control.exercise_steps == (round((start - SETTLE).days * 31 / days),)
    assert price_bermudan_swaption_on_lattice(lattice, contract_spec=contract) > 0


@pytest.mark.parametrize("dt,steps", [(0.5, 2), (1.0, 4)])
def test_explicit_clock_rejects_truncated_or_collapsed_coupon_grid(dt, steps):
    spec = BermudanSwaptionTreeSpec(
        notional=100, strike=0.05, exercise_dates=(date(2025, 11, 15),),
        swap_end=date(2026, 11, 15), swap_frequency=Frequency.QUARTERLY,
        model_time_day_count=DayCountConvention.ACT_365,
    )
    with pytest.raises(ValueError, match="coupon"):
        build_bermudan_swaption_coupon_map(
            spec, settlement=SETTLE, swap_start=spec.exercise_dates[0], dt=dt, n_steps=steps,
        )


def test_explicit_clock_preserves_exercise_order_relative_to_coupon():
    spec = BermudanSwaptionTreeSpec(
        notional=100, strike=0.05,
        exercise_dates=(date(2025, 11, 15), date(2026, 5, 14)),
        swap_end=date(2026, 11, 15), model_time_day_count=DayCountConvention.ACT_365,
    )
    grid = dict(settlement=SETTLE, swap_start=spec.exercise_dates[0], dt=0.05, n_steps=60)
    with pytest.raises(ValueError, match="coupon"):
        build_bermudan_swaption_coupon_map(spec, **grid)
    same_day = replace(spec, exercise_dates=(spec.exercise_dates[0], date(2026, 5, 15)))
    assert tuple(build_bermudan_swaption_coupon_map(same_day, **grid)) == (30, 40)


def test_bermudan_swaption_lattice_uses_resolved_mean_reversion(monkeypatch):
    import trellis.models.bermudan_swaption_tree as module

    captured = {}

    def fake_build_lattice(topology, mesh, model, calibration_target=None, **params):
        captured.update(params)
        return object()

    monkeypatch.setattr(module, "build_lattice", fake_build_lattice)

    lattice = module.build_bermudan_swaption_lattice(
        _market_state(),
        _Spec(),
        model="hull_white",
        mean_reversion=0.0625,
        sigma=0.009,
        n_steps=96,
    )

    assert lattice is not None
    assert captured["a"] == pytest.approx(0.0625)
    assert captured["sigma"] == pytest.approx(0.009)
    assert captured["n_steps"] == 96


def test_price_bermudan_swaption_tree_ignores_expired_exercise_dates_after_settlement():
    market_state = MarketState(
        as_of=date(2026, 1, 15),
        settlement=date(2026, 1, 15),
        discount=YieldCurve.flat(0.05, max_tenor=31.0),
        vol_surface=FlatVol(0.20),
    )
    full_schedule = _Spec(
        exercise_dates=(
            date(2025, 11, 15),
            date(2026, 11, 15),
            date(2027, 11, 15),
            date(2028, 11, 15),
            date(2029, 11, 15),
        ),
    )
    remaining_schedule = _Spec(
        exercise_dates=(
            date(2026, 11, 15),
            date(2027, 11, 15),
            date(2028, 11, 15),
            date(2029, 11, 15),
        ),
    )

    full_price = price_bermudan_swaption_tree(
        market_state,
        full_schedule,
        model="hull_white",
        n_steps=120,
    )
    remaining_price = price_bermudan_swaption_tree(
        market_state,
        remaining_schedule,
        model="hull_white",
        n_steps=120,
    )

    assert full_price == pytest.approx(remaining_price, rel=1e-9)


def test_price_bermudan_swaption_tree_uses_market_state_hull_white_params():
    market_state = _market_state()
    spec = _Spec(exercise_dates=(date(2026, 11, 15),), swap_end=date(2031, 11, 15))
    calibrated_state = replace(
        market_state,
        model_parameters={
            "model_family": "hull_white",
            "mean_reversion": 0.03,
            "sigma": 0.004,
        },
    )

    via_market_state = price_bermudan_swaption_tree(
        calibrated_state,
        spec,
        model="hull_white",
        n_steps=120,
    )
    via_explicit = price_bermudan_swaption_tree(
        market_state,
        spec,
        model="hull_white",
        mean_reversion=0.03,
        sigma=0.004,
        n_steps=120,
    )

    assert via_market_state == pytest.approx(via_explicit, rel=1e-10)
