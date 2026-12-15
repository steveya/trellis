"""Regression tests for compatibility-wrapper schedule and execution adoption."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from trellis.core.market_state import MarketState
from trellis.core.types import DayCountConvention, Frequency
from trellis.curves.yield_curve import YieldCurve
from trellis.instruments._agent.agentcap import AgentCapPayoff, AgentCapSpec
from trellis.instruments._agent.agentfloor import AgentFloorPayoff, AgentFloorSpec
from trellis.instruments._agent.swaption import SwaptionPayoff, SwaptionSpec
from trellis.instruments.cap import CapFloorSpec, CapPayoff, FloorPayoff
from trellis.models.black import black76_call
from trellis.models.calibration.rates import swaption_terms
from trellis.models.rate_cap_floor import price_rate_cap_floor_strip_analytical
from trellis.models.vol_surface import FlatVol


SETTLE = date(2024, 11, 15)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _market_state(rate: float = 0.05, vol: float = 0.20) -> MarketState:
    curve = YieldCurve.flat(rate)
    return MarketState(
        as_of=SETTLE,
        settlement=SETTLE,
        discount=curve,
        vol_surface=FlatVol(vol),
    )


@pytest.mark.parametrize("spec_type,side", [(AgentCapSpec, "call"), (AgentFloorSpec, "put")])
def test_execution_backed_rate_options_keep_mc_controls(spec_type, side, monkeypatch):
    from trellis.core.date_utils import build_payment_timeline
    from trellis.instruments._agent._period_rate_option_static_leg import (
        build_period_rate_option_execution_payoff,
    )
    from trellis.models import rate_cap_floor

    spec = spec_type(
        notional=1_000_000, strike=0.05, start_date=date(2025, 2, 15),
        end_date=date(2026, 2, 15), n_paths=136, seed=0, model_time_day_count="ACT/365",
    )
    timeline = build_payment_timeline(
        spec.start_date, spec.end_date, spec.frequency,
        day_count=spec.day_count, time_origin=SETTLE,
    )
    seen = []
    original = rate_cap_floor.price_rate_cap_floor_strip_monte_carlo

    def observe(market, **kwargs):
        seen.append(kwargs)
        return original(market, **kwargs)

    monkeypatch.setattr(rate_cap_floor, "price_rate_cap_floor_strip_monte_carlo", observe)

    def price(terms):
        return build_period_rate_option_execution_payoff(
            terms, timeline, option_side=side, label="mc", method="monte_carlo",
        ).evaluate(_market_state())

    with pytest.raises(NotImplementedError, match="model_time_day_count"):
        price(spec)
    assert price(replace(spec, model_time_day_count=None)) > 0
    assert seen[0]["model_time_day_count"] == "ACT/365"
    assert [(call["n_paths"], call["seed"]) for call in seen] == [(136, 0)] * 2


def test_agent_cap_matches_reference_cap_payoff_after_timeline_migration():
    spec = AgentCapSpec(
        notional=1_000_000,
        strike=0.05,
        start_date=date(2025, 2, 15),
        end_date=date(2027, 2, 15),
        frequency=Frequency.QUARTERLY,
        day_count=DayCountConvention.ACT_360,
        rate_index="USD-SOFR-3M",
    )
    market_state = _market_state()

    agent_price = AgentCapPayoff(spec).evaluate(market_state)
    reference_price = CapPayoff(
        CapFloorSpec(
            notional=spec.notional,
            strike=spec.strike,
            start_date=spec.start_date,
            end_date=spec.end_date,
            frequency=spec.frequency,
            day_count=spec.day_count,
            rate_index=spec.rate_index,
        )
    ).evaluate(market_state)

    assert agent_price == pytest.approx(reference_price)


def test_agent_floor_matches_reference_floor_payoff_after_execution_migration():
    spec = AgentFloorSpec(
        notional=1_000_000,
        strike=0.05,
        start_date=date(2025, 2, 15),
        end_date=date(2027, 2, 15),
        frequency=Frequency.QUARTERLY,
        day_count=DayCountConvention.ACT_360,
        rate_index="USD-SOFR-3M",
    )
    market_state = _market_state()

    agent_price = AgentFloorPayoff(spec).evaluate(market_state)
    reference_price = FloorPayoff(
        CapFloorSpec(
            notional=spec.notional,
            strike=spec.strike,
            start_date=spec.start_date,
            end_date=spec.end_date,
            frequency=spec.frequency,
            day_count=spec.day_count,
            rate_index=spec.rate_index,
        )
    ).evaluate(market_state)

    assert agent_price == pytest.approx(reference_price)


def test_agent_cap_preserves_shifted_black_terms_after_execution_migration():
    spec = AgentCapSpec(
        notional=1_000_000,
        strike=0.04,
        start_date=date(2025, 2, 15),
        end_date=date(2028, 2, 15),
        frequency=Frequency.QUARTERLY,
        day_count=DayCountConvention.ACT_360,
        rate_index="USD-SOFR-3M",
        model="shifted_black",
        shift=0.01,
    )
    market_state = replace(
        _market_state(rate=0.035, vol=0.22),
        model_parameters={"shift": 0.01, "shifted_black_vol": 0.24},
    )

    agent_price = AgentCapPayoff(spec).evaluate(market_state)
    reference_price = price_rate_cap_floor_strip_analytical(
        market_state,
        instrument_class="cap",
        notional=spec.notional,
        strike=spec.strike,
        start_date=spec.start_date,
        end_date=spec.end_date,
        frequency=spec.frequency,
        day_count=spec.day_count,
        rate_index=spec.rate_index,
        model=spec.model,
        shift=spec.shift,
    )

    assert agent_price == pytest.approx(reference_price)


@pytest.mark.parametrize("generated", [False, True])
def test_swaption_spec_keeps_positional_index_and_direction(generated):
    from dataclasses import fields
    from trellis.agent.executor import _generate_skeleton
    from trellis.agent.planner import STATIC_SPECS

    schema = STATIC_SPECS["swaption"]
    spec_type = SwaptionSpec
    if generated:
        namespace = {}
        exec(_generate_skeleton(schema, "European payer swaption"), namespace)
        spec_type = namespace["SwaptionSpec"]
    expiry = date(2025, 11, 15)
    spec = spec_type(
        1_000_000, 0.04, expiry, expiry, date(2030, 11, 15),
        Frequency.SEMI_ANNUAL, DayCountConvention.ACT_360, "USD-SOFR-3M", False,
    )
    assert (spec.rate_index, spec.is_payer) == ("USD-SOFR-3M", False)
    assert [f.name for f in fields(spec)] == [f.name for f in schema.fields]
    assert (spec.float_frequency, spec.float_day_count, spec.model_time_day_count) == (None,) * 3
    explicit = replace(
        spec, float_frequency=Frequency.QUARTERLY, float_day_count=DayCountConvention.ACT_360,
        model_time_day_count=DayCountConvention.THIRTY_360,
    )
    assert SwaptionPayoff(explicit).evaluate(_market_state()) > 0


def test_agent_swaption_matches_swaption_terms_formula_after_timeline_migration():
    spec = SwaptionSpec(
        notional=2_000_000,
        strike=0.045,
        expiry_date=date(2025, 11, 15),
        swap_start=date(2025, 11, 15),
        swap_end=date(2030, 11, 15),
        swap_frequency=Frequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_360,
        rate_index="USD-SOFR-3M",
        is_payer=True,
    )
    market_state = _market_state(rate=0.04, vol=0.18)

    price = SwaptionPayoff(spec).evaluate(market_state)
    expiry, annuity, forward_swap_rate, payment_count = swaption_terms(spec, market_state)
    sigma = market_state.vol_surface.black_vol(expiry, spec.strike)
    expected = spec.notional * annuity * float(black76_call(forward_swap_rate, spec.strike, sigma, expiry))

    assert payment_count > 0
    assert price == pytest.approx(expected)


def test_generated_schedule_heavy_routes_no_longer_reconstruct_period_starts_manually():
    targets = {
        REPO_ROOT / "trellis" / "instruments" / "_agent" / "agentcap.py": (
            "build_payment_timeline",
        ),
        REPO_ROOT / "trellis" / "instruments" / "_agent" / "agentfloor.py": (
            "build_payment_timeline",
        ),
        REPO_ROOT / "trellis" / "instruments" / "_agent" / "swaption.py": (
            "resolve_swaption_black76_inputs",
            "price_swaption_black76_raw",
        ),
    }

    for path, required_symbols in targets.items():
        text = path.read_text()
        assert "schedule[:-1]" not in text
        assert "[spec.start_date] +" not in text
        for required_symbol in required_symbols:
            assert required_symbol in text


def test_black76_forward_rate_guidance_prefers_timeline_builders():
    cookbook_text = (
        REPO_ROOT / "trellis" / "agent" / "knowledge" / "canonical" / "cookbooks.yaml"
    ).read_text()
    prompts_text = (REPO_ROOT / "trellis" / "agent" / "prompts.py").read_text()

    assert "build_payment_timeline" in cookbook_text
    assert "starts = [spec.start_date] + schedule[:-1]" not in cookbook_text
    assert "prefer `build_payment_timeline" in prompts_text
