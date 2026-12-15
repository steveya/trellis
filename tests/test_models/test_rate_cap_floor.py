from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from trellis.agent.benchmark_contracts import benchmark_spec_overrides
from trellis.agent.financepy_reference import price_financepy_reference
from trellis.agent.task_manifests import load_task_manifest
from trellis.core.market_state import MarketState
from trellis.core.date_utils import build_payment_timeline, year_fraction
from trellis.core.types import DayCountConvention, Frequency
from trellis.curves.date_aware_flat_curve import DateAwareFlatYieldCurve
from trellis.curves.yield_curve import YieldCurve
from trellis.instruments.cap import CapFloorSpec, CapPayoff
from trellis.models.rate_cap_floor import (
    CapFloorPeriod,
    price_rate_cap_floor_strip_analytical,
    price_rate_cap_floor_strip_monte_carlo,
)
from trellis.models.black import black76_call
from trellis.models.vol_surface import FlatVol


SETTLE = date(2024, 11, 15)
ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class _GeneratedAgentCapSpec:
    """Minimal fresh-generated cap spec shape without model-specific fields."""

    notional: float
    strike: float
    start_date: date
    end_date: date
    frequency: Frequency = Frequency.QUARTERLY
    day_count: DayCountConvention = DayCountConvention.ACT_360
    rate_index: str | None = None


def _market_state(rate=0.05, vol=0.20):
    curve = YieldCurve.flat(rate)
    return MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=curve,
        vol_surface=FlatVol(vol),
    )


def _cap_spec(**overrides):
    defaults = dict(
        notional=1_000_000,
        strike=0.04,
        start_date=date(2025, 2, 15),
        end_date=date(2030, 2, 15),
        frequency=Frequency.QUARTERLY,
        day_count=DayCountConvention.ACT_360,
        rate_index=None,
    )
    defaults.update(overrides)
    return CapFloorSpec(**defaults)


@pytest.mark.parametrize("key,value", [
    ("n_paths", 0), ("n_paths", -1), ("n_paths", True), ("n_paths", 1.5),
    ("n_paths", None), ("seed", -1), ("seed", 2**32), ("seed", 2.5),
    ("seed", False), ("seed", "42"),
])
def test_invalid_sampling_controls_fail_before_resolving_terms(key, value):
    with pytest.raises(ValueError, match=key):
        price_rate_cap_floor_strip_monte_carlo(None, _cap_spec(), **{key: value})


def test_sampling_control_boundaries_are_executable():
    for seed in (None, 0, 2**32 - 1):
        assert price_rate_cap_floor_strip_monte_carlo(
            _market_state(), _cap_spec(), n_paths=1, seed=seed,
        ) >= 0


def test_rate_cap_floor_strip_monte_carlo_tracks_analytical_reference():
    market_state = _market_state(rate=0.05, vol=0.20)
    spec = _cap_spec()

    analytical = price_rate_cap_floor_strip_analytical(
        market_state,
        spec,
        instrument_class="cap",
    )
    monte_carlo = price_rate_cap_floor_strip_monte_carlo(
        market_state,
        spec,
        instrument_class="cap",
        n_paths=20000,
        seed=7,
    )

    assert analytical > 0.0
    assert monte_carlo > 0.0
    assert monte_carlo == pytest.approx(analytical, rel=0.20)


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
def test_monte_carlo_declared_model_clock_rejects_inferred_act360(instrument_class):
    market = _market_state()
    spec = _cap_spec()
    # Omission retains the time-only curve / inferred ACT/360 schedule behavior.
    assert price_rate_cap_floor_strip_monte_carlo(
        market, spec, instrument_class=instrument_class, n_paths=100, seed=7
    ) > 0.0
    with pytest.raises(NotImplementedError, match="model_time_day_count.*ACT/365"):
        price_rate_cap_floor_strip_monte_carlo(
            market, spec, instrument_class=instrument_class, n_paths=100, seed=7,
            model_time_day_count="ACT/365",
        )


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
def test_monte_carlo_spec_only_clock_survives_spec_coercion(instrument_class):
    spec = SimpleNamespace(**vars(_cap_spec()), model_time_day_count="ACT/365")
    with pytest.raises(NotImplementedError, match="model_time_day_count.*ACT/365"):
        price_rate_cap_floor_strip_monte_carlo(
            _market_state(), spec, instrument_class=instrument_class, n_paths=100,
        )


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
@pytest.mark.parametrize(
    "shape", ["explicit_periods", "schedule_aliases", "dated_discount", "dated_forecast", "inferred_act365"]
)
def test_monte_carlo_declared_model_clock_preserves_matching_execution(instrument_class, shape):
    market = _market_state()
    spec = _cap_spec()
    kwargs = {}
    if shape in {"explicit_periods", "schedule_aliases"}:
        boundary = date(2025, 5, 15)
        if shape == "explicit_periods":
            kwargs["periods"] = (CapFloorPeriod(spec.start_date, boundary, boundary, spec.start_date),)
        else:
            kwargs.update(
                accrual_dates=(spec.start_date, boundary),
                coupon_dates=(boundary,),
                fixing_dates=(spec.start_date,),
            )
    elif shape in {"dated_discount", "dated_forecast"}:
        dated_curve = DateAwareFlatYieldCurve(value_date=SETTLE, flat_rate=0.05)
        market = MarketState(
            as_of=SETTLE,
            settlement=SETTLE,
            discount=dated_curve if shape == "dated_discount" else market.discount,
            forecast_curves={"USD-SOFR-3M": dated_curve} if shape == "dated_forecast" else {},
            vol_surface=market.vol_surface,
        )
        spec = _cap_spec(rate_index="USD-SOFR-3M" if shape == "dated_forecast" else None)
    else:
        spec = _cap_spec(day_count=DayCountConvention.ACT_365)
    legacy_price = price_rate_cap_floor_strip_monte_carlo(
        market, spec, instrument_class=instrument_class, n_paths=100, seed=7, **kwargs
    )
    assert price_rate_cap_floor_strip_monte_carlo(
        market, spec, instrument_class=instrument_class, n_paths=100, seed=7,
        model_time_day_count="ACT/365", **kwargs
    ) == legacy_price


@pytest.mark.parametrize("clock", ["ACT/360", "ACT/ACT", "ACT/365F", "", 0])
@pytest.mark.parametrize("collar", [False, True])
def test_monte_carlo_rejects_unsupported_model_clock_even_on_act365_execution(clock, collar):
    kwargs = {"cap_strike": 0.04, "floor_strike": 0.03} if collar else {}
    with pytest.raises(NotImplementedError, match="model_time_day_count.*ACT/365"):
        price_rate_cap_floor_strip_monte_carlo(
            _market_state(), _cap_spec(day_count=DayCountConvention.ACT_365),
            model_time_day_count=clock, n_paths=100, **kwargs,
        )


def test_rate_cap_floor_strip_helpers_accept_keyword_contract_fields():
    market_state = _market_state(rate=0.05, vol=0.20)
    spec = _cap_spec(rate_index="USD-SOFR-3M")

    analytical_from_spec = price_rate_cap_floor_strip_analytical(
        market_state,
        spec,
        instrument_class="cap",
    )
    monte_carlo_from_spec = price_rate_cap_floor_strip_monte_carlo(
        market_state,
        spec,
        instrument_class="cap",
        n_paths=20000,
        seed=7,
    )

    analytical_from_kwargs = price_rate_cap_floor_strip_analytical(
        market_state=market_state,
        instrument_class="cap",
        notional=spec.notional,
        strike=spec.strike,
        start_date=spec.start_date,
        end_date=spec.end_date,
        frequency=spec.frequency,
        day_count=spec.day_count,
        rate_index=spec.rate_index,
    )
    monte_carlo_from_kwargs = price_rate_cap_floor_strip_monte_carlo(
        market_state=market_state,
        instrument_class="cap",
        notional=spec.notional,
        strike=spec.strike,
        start_date=spec.start_date,
        end_date=spec.end_date,
        frequency=spec.frequency,
        day_count=spec.day_count,
        rate_index=spec.rate_index,
        n_paths=20000,
        seed=7,
    )

    assert analytical_from_kwargs == pytest.approx(analytical_from_spec)
    assert monte_carlo_from_kwargs == pytest.approx(monte_carlo_from_spec)


def test_rate_cap_floor_strip_matches_legacy_cap_payoff_on_flat_curve():
    market_state = _market_state(rate=0.05, vol=0.20)
    spec = _cap_spec(
        strike=0.05,
        start_date=date(2025, 2, 15),
        end_date=date(2027, 2, 15),
        rate_index="USD-SOFR-3M",
    )

    helper_price = price_rate_cap_floor_strip_analytical(
        market_state,
        spec,
        instrument_class="cap",
    )
    legacy_price = CapPayoff(spec).evaluate(market_state)

    assert helper_price == pytest.approx(legacy_price)


@pytest.mark.parametrize(
    "model_overrides",
    (
        {"model": "shifted_black", "shift": 0.01},
        {"model": "sabr", "sabr": {"alpha": 0.025, "beta": 0.5, "rho": -0.2, "nu": 0.35}},
    ),
)
def test_rate_cap_floor_strip_explicit_model_kwargs_override_generic_spec(model_overrides):
    curve = DateAwareFlatYieldCurve(
        value_date=SETTLE,
        flat_rate=0.0425,
        curve_day_count=DayCountConvention.ACT_ACT_ISDA,
    )
    market_state = MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=curve,
        forecast_curves={"USD-SOFR-3M": curve},
        vol_surface=FlatVol(0.20),
        model_parameters={
            "shifted_black_vol": 0.19,
            "shift": 0.01,
            "sabr": {
                "alpha": 0.025,
                "beta": 0.5,
                "rho": -0.2,
                "nu": 0.35,
            },
        },
    )
    generated_spec = _GeneratedAgentCapSpec(
        notional=1_000_000,
        strike=0.04,
        start_date=SETTLE,
        end_date=date(2029, 11, 15),
        rate_index="USD-SOFR-3M",
    )
    canonical_spec = CapFloorSpec(
        notional=generated_spec.notional,
        strike=generated_spec.strike,
        start_date=generated_spec.start_date,
        end_date=generated_spec.end_date,
        frequency=generated_spec.frequency,
        day_count=generated_spec.day_count,
        rate_index=generated_spec.rate_index,
        **model_overrides,
    )

    black_price = price_rate_cap_floor_strip_analytical(
        market_state,
        generated_spec,
        instrument_class="cap",
    )
    overridden_price = price_rate_cap_floor_strip_analytical(
        market_state,
        generated_spec,
        instrument_class="cap",
        **model_overrides,
    )
    canonical_price = price_rate_cap_floor_strip_analytical(
        market_state,
        canonical_spec,
        instrument_class="cap",
    )

    assert overridden_price == pytest.approx(canonical_price)
    assert abs(overridden_price - black_price) > 1.0


def test_rate_cap_floor_strip_helpers_preserve_explicit_period_schedule():
    market_state = _market_state(rate=0.05, vol=0.20)
    periods = (
        CapFloorPeriod(
            start_date=date(2025, 2, 15),
            end_date=date(2025, 4, 15),
            payment_date=date(2025, 4, 17),
            fixing_date=date(2025, 2, 14),
        ),
        CapFloorPeriod(
            start_date=date(2025, 4, 15),
            end_date=date(2025, 8, 15),
            payment_date=date(2025, 8, 18),
            fixing_date=date(2025, 4, 14),
        ),
    )

    price = price_rate_cap_floor_strip_analytical(
        market_state=market_state,
        instrument_class="cap",
        periods=periods,
        notional=1_000_000.0,
        strike=0.04,
        start_date=date(2025, 2, 15),
        end_date=date(2025, 8, 15),
        frequency=Frequency.QUARTERLY,
        day_count=DayCountConvention.ACT_360,
        rate_index=None,
    )

    expected = 0.0
    for period in periods:
        fixing_years = max(
            year_fraction(SETTLE, period.fixing_date, DayCountConvention.ACT_365),
            0.0,
        )
        end_years = max(
            year_fraction(SETTLE, period.end_date, DayCountConvention.ACT_365),
            fixing_years + 1e-6,
        )
        payment_years = max(
            year_fraction(SETTLE, period.payment_date, DayCountConvention.ACT_365),
            fixing_years,
        )
        accrual = year_fraction(period.start_date, period.end_date, DayCountConvention.ACT_360)
        forward = float(market_state.forward_curve.forward_rate(fixing_years, end_years))
        discount_factor = float(market_state.discount.discount(payment_years))
        volatility = float(market_state.vol_surface.black_vol(max(fixing_years, 1e-6), 0.04))
        expected += (
            1_000_000.0
            * accrual
            * discount_factor
            * float(black76_call(forward, 0.04, volatility, fixing_years))
        )

    assert price == pytest.approx(expected)


def test_rate_cap_floor_strip_accepts_generated_schedule_alias_collar_fields():
    market_state = _market_state(rate=0.05, vol=0.20)
    accrual_dates = (
        date(2025, 2, 15),
        date(2025, 5, 15),
        date(2025, 8, 15),
    )
    coupon_dates = (
        date(2025, 5, 16),
        date(2025, 8, 18),
    )
    periods = (
        CapFloorPeriod(
            start_date=accrual_dates[0],
            end_date=accrual_dates[1],
            payment_date=coupon_dates[0],
            fixing_date=accrual_dates[0],
        ),
        CapFloorPeriod(
            start_date=accrual_dates[1],
            end_date=accrual_dates[2],
            payment_date=coupon_dates[1],
            fixing_date=accrual_dates[1],
        ),
    )

    alias_price = price_rate_cap_floor_strip_analytical(
        market_state=market_state,
        notional=1_000_000.0,
        strike=0.04,
        start_date=accrual_dates[0],
        end_date=accrual_dates[-1],
        accrual_dates=accrual_dates,
        coupon_dates=coupon_dates,
        cap_strike=0.04,
        floor_strike=0.02,
        is_payer=True,
        day_count=DayCountConvention.ACT_360,
        frequency=Frequency.QUARTERLY,
    )
    expected = price_rate_cap_floor_strip_analytical(
        market_state=market_state,
        notional=1_000_000.0,
        strike=0.04,
        start_date=accrual_dates[0],
        end_date=accrual_dates[-1],
        periods=periods,
        instrument_class="cap",
        day_count=DayCountConvention.ACT_360,
        frequency=Frequency.QUARTERLY,
    ) - price_rate_cap_floor_strip_analytical(
        market_state=market_state,
        notional=1_000_000.0,
        strike=0.02,
        start_date=accrual_dates[0],
        end_date=accrual_dates[-1],
        periods=periods,
        instrument_class="floor",
        day_count=DayCountConvention.ACT_360,
        frequency=Frequency.QUARTERLY,
    )

    monte_carlo_alias_price = price_rate_cap_floor_strip_monte_carlo(
        market_state=market_state,
        notional=1_000_000.0,
        strike=0.04,
        start_date=accrual_dates[0],
        end_date=accrual_dates[-1],
        accrual_dates=accrual_dates,
        coupon_dates=coupon_dates,
        cap_strike=0.04,
        floor_strike=0.02,
        is_payer=True,
        day_count=DayCountConvention.ACT_360,
        frequency=Frequency.QUARTERLY,
        n_paths=30000,
        seed=23,
    )

    assert alias_price == pytest.approx(expected)
    assert monte_carlo_alias_price == pytest.approx(alias_price, rel=0.25)


@pytest.mark.parametrize(
    "helper",
    [
        price_rate_cap_floor_strip_analytical,
        price_rate_cap_floor_strip_monte_carlo,
    ],
)
@pytest.mark.parametrize(
    "call_terms",
    [
        {"call_price": 0.0},
        {"exercise_dates": (date(2026, 11, 15),)},
    ],
)
def test_non_callable_rate_strip_helpers_reject_call_terms(helper, call_terms):
    market_state = _market_state(rate=0.05, vol=0.20)

    with pytest.raises(
        NotImplementedError,
        match="callable-collar control and continuation",
    ):
        helper(
            market_state=market_state,
            notional=1_000_000.0,
            strike=0.04,
            start_date=date(2025, 2, 15),
            end_date=date(2030, 2, 15),
            day_count=DayCountConvention.ACT_360,
            frequency=Frequency.QUARTERLY,
            **call_terms,
        )


def test_rate_cap_floor_strip_includes_known_first_fixing_intrinsic():
    market_state = _market_state(rate=0.05, vol=0.20)
    today_start = _cap_spec(start_date=SETTLE, end_date=date(2025, 11, 15))
    later_start = _cap_spec(start_date=date(2025, 2, 15), end_date=date(2025, 11, 15))

    with_first = price_rate_cap_floor_strip_analytical(market_state, today_start, instrument_class="cap")
    without_first = price_rate_cap_floor_strip_analytical(market_state, later_start, instrument_class="cap")

    timeline = build_payment_timeline(
        today_start.start_date,
        later_start.start_date,
        today_start.frequency,
        day_count=today_start.day_count,
        time_origin=market_state.settlement,
        label="cap_floor_known_fixing",
    )
    first_period = timeline[0]
    payment_years = float(first_period.t_payment or 0.0)
    end_years = float(first_period.t_end or payment_years)
    expected_first_caplet = (
        today_start.notional
        * year_fraction(first_period.start_date, first_period.end_date, today_start.day_count)
        * float(market_state.discount.discount(payment_years))
        * max(
            float(market_state.forward_curve.forward_rate(0.0, end_years))
            - today_start.strike,
            0.0,
        )
    )

    assert with_first > without_first
    assert with_first - without_first == pytest.approx(expected_first_caplet, rel=1e-6)


def test_rate_cap_floor_strip_matches_financepy_flat_curve_conventions_with_date_aware_curves():
    curve = DateAwareFlatYieldCurve(
        value_date=SETTLE,
        flat_rate=0.0425,
        curve_day_count=DayCountConvention.ACT_ACT_ISDA,
    )
    market_state = MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=curve,
        forecast_curves={"USD-SOFR-3M": curve},
        vol_surface=FlatVol(0.20),
    )
    spec = _cap_spec(
        start_date=SETTLE,
        end_date=date(2029, 11, 15),
        rate_index="USD-SOFR-3M",
        calendar_name="weekend_only",
        business_day_adjustment="following",
    )

    price = price_rate_cap_floor_strip_analytical(
        market_state,
        spec,
        instrument_class="cap",
    )

    assert price == pytest.approx(26125.903527846524, rel=1e-6)


@pytest.mark.parametrize("task_id", ["F004", "F005"])
def test_rate_cap_floor_strip_honors_benchmark_model_semantics(task_id: str):
    pytest.importorskip("financepy")

    tasks = {
        task["id"]: task
        for task in load_task_manifest("TASKS_BENCHMARK_FINANCEPY.yaml", root=ROOT)
    }
    task = tasks[task_id]
    overrides = benchmark_spec_overrides(task, root=ROOT)
    instrument_class = overrides.pop("instrument_class")
    spec = CapFloorSpec(**overrides)
    curve = DateAwareFlatYieldCurve(
        value_date=SETTLE,
        flat_rate=0.0425,
        curve_day_count=DayCountConvention.ACT_ACT_ISDA,
    )
    market_state = MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=curve,
        forecast_curves={"USD-SOFR-3M": curve},
        vol_surface=FlatVol(0.20),
        model_parameters={
            "shifted_black_vol": 0.19,
            "shift": 0.01,
            "sabr": {
                "alpha": 0.025,
                "beta": 0.5,
                "rho": -0.2,
                "nu": 0.35,
            },
        },
    )

    trellis_price = price_rate_cap_floor_strip_analytical(
        market_state,
        spec,
        instrument_class=instrument_class or "cap",
    )
    financepy_price = price_financepy_reference(task, root=ROOT)["outputs"]["price"]

    assert trellis_price == pytest.approx(financepy_price, rel=1e-3)
