"""Build planning for the agent — gap analysis, spec schemas, step decomposition."""

from __future__ import annotations

import re
from dataclasses import dataclass

from trellis.core.capabilities import analyze_gap, normalize_capability_name


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FieldDef:
    """One field definition for a payoff specification (name, type, description, optional default)."""
    name: str
    type: str  # "float", "int", "str", "bool", "date", "str | None", "tuple[date, ...]", ...
    description: str
    default: str | None = None  # None = required; otherwise a Python literal string


@dataclass(frozen=True)
class SpecSchema:
    """Complete field schema for a payoff specification class, used to generate code without LLM involvement."""
    class_name: str
    spec_name: str
    requirements: list[str]
    fields: list[FieldDef]


@dataclass(frozen=True)
class BuildStep:
    """One ordered engineering task in the deterministic build plan."""
    module_path: str
    description: str
    depends_on: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()
    capability_provided: str | None = None


@dataclass(frozen=True)
class BuildPlan:
    """Deterministic build plan plus gap-analysis context for one product."""
    steps: list[BuildStep]
    description: str
    payoff_class_name: str
    requirements: frozenset[str]
    satisfied: frozenset[str]
    missing: frozenset[str]
    spec_schema: SpecSchema | None = None


# ---------------------------------------------------------------------------
# Static spec schemas for common instruments
# ---------------------------------------------------------------------------

STATIC_SPECS: dict[str, SpecSchema] = {
    "swaption": SpecSchema(
        class_name="SwaptionPayoff",
        spec_name="SwaptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional amount"),
            FieldDef("strike", "float", "Strike rate (fixed rate of underlying swap)"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("swap_start", "date", "Underlying swap start date"),
            FieldDef("swap_end", "date", "Underlying swap end date"),
            FieldDef("swap_frequency", "Frequency", "Fixed-leg payment frequency", "Frequency.SEMI_ANNUAL"),
            FieldDef("day_count", "DayCountConvention", "Fixed-leg day count convention", "DayCountConvention.ACT_360"),
            FieldDef("rate_index", "str | None", "Forecast curve key for multi-curve", "None"),
            FieldDef("is_payer", "bool", "True=payer swaption, False=receiver", "True"),
            FieldDef("float_frequency", "Frequency | None", "Optional floating-leg payment frequency; defaults to the fixed leg", "None"),
            FieldDef("float_day_count", "DayCountConvention | None", "Optional floating-leg day count; defaults to the fixed leg", "None"),
            FieldDef("model_time_day_count", "DayCountConvention | None", "Optional model-time day count; defaults to the fixed leg", "None"),
            FieldDef("tree_steps", "int | None", "Optional Hull-White lattice step count", "None"),
            FieldDef("n_paths", "int", "Hull-White Monte Carlo path count", "20000"),
            FieldDef("n_steps", "int", "Hull-White Monte Carlo time-step count", "64"),
            FieldDef("seed", "int", "Hull-White Monte Carlo random seed", "42"),
        ],
    ),
    "zcb_option": SpecSchema(
        class_name="ZCBOptionPayoff",
        spec_name="ZCBOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Face value / notional of the underlying bond"),
            FieldDef("strike", "float", "Strike quoted per unit face or on the stated notional"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("bond_maturity_date", "date", "Underlying zero-coupon bond maturity date"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
        ],
    ),
    "short_rate_bond": SpecSchema(
        class_name="ShortRateBondPayoff",
        spec_name="ShortRateBondSpec",
        requirements=["discount_curve", "model_parameters"],
        fields=[
            FieldDef("notional", "float", "Face value / notional"),
            FieldDef("maturity_date", "date", "Zero-coupon bond maturity date"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("tree_steps", "int", "Tree time steps for lattice comparison targets", "360"),
        ],
    ),
    "cap": SpecSchema(
        class_name="AgentCapPayoff",
        spec_name="AgentCapSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional amount"),
            FieldDef("strike", "float", "Cap strike rate"),
            FieldDef("start_date", "date", "First accrual period start"),
            FieldDef("end_date", "date", "Final payment date"),
            FieldDef("frequency", "Frequency", "Caplet frequency", "Frequency.QUARTERLY"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("rate_index", "str | None", "Forecast curve key", "None"),
            FieldDef("model", "str | None", "Cap/floor model override", "None"),
            FieldDef("shift", "float | None", "Shift for shifted-Black pricing", "None"),
            FieldDef("sabr", "dict[str, float] | None", "SABR parameter bundle", "None"),
            FieldDef("model_time_day_count", "str | None", "Optional Monte Carlo model-clock assertion", "None"),
            FieldDef("n_paths", "int", "Monte Carlo samples per caplet", "20000"),
            FieldDef("seed", "int", "Monte Carlo random seed", "42"),
        ],
    ),
    "floor": SpecSchema(
        class_name="AgentFloorPayoff",
        spec_name="AgentFloorSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional amount"),
            FieldDef("strike", "float", "Floor strike rate"),
            FieldDef("start_date", "date", "First accrual period start"),
            FieldDef("end_date", "date", "Final payment date"),
            FieldDef("frequency", "Frequency", "Floorlet frequency", "Frequency.QUARTERLY"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("rate_index", "str | None", "Forecast curve key", "None"),
            FieldDef("model", "str | None", "Cap/floor model override", "None"),
            FieldDef("shift", "float | None", "Shift for shifted-Black pricing", "None"),
            FieldDef("sabr", "dict[str, float] | None", "SABR parameter bundle", "None"),
            FieldDef("model_time_day_count", "str | None", "Optional Monte Carlo model-clock assertion", "None"),
            FieldDef("n_paths", "int", "Monte Carlo samples per caplet", "20000"),
            FieldDef("seed", "int", "Monte Carlo random seed", "42"),
        ],
    ),
    "period_rate_option_strip": SpecSchema(
        class_name="PeriodRateOptionStripPayoff",
        spec_name="PeriodRateOptionStripSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional amount"),
            FieldDef("start_date", "date", "First accrual period start"),
            FieldDef("end_date", "date", "Final accrual or payment date"),
            FieldDef("instrument_class", "str | None", "Strip style: cap, floor, or collar-compatible alias", "None"),
            FieldDef("strike", "float | None", "Common strike for vanilla cap/floor strips", "None"),
            FieldDef("cap_strike", "float | None", "Cap strike for collar-style strips", "None"),
            FieldDef("floor_strike", "float | None", "Floor strike for collar-style strips", "None"),
            FieldDef("call_price", "float | None", "Callable exercise price or callable premium adjustment", "None"),
            FieldDef("exercise_dates", "tuple[date, ...] | None", "Ordered callable exercise dates", "None"),
            FieldDef("coupon_dates", "tuple[date, ...] | None", "Explicit coupon or payment dates", "None"),
            FieldDef("payment_dates", "tuple[date, ...] | None", "Explicit payment dates", "None"),
            FieldDef("accrual_dates", "tuple[date, ...] | None", "Explicit accrual boundary dates", "None"),
            FieldDef("fixing_dates", "tuple[date, ...] | None", "Explicit fixing dates", "None"),
            FieldDef("is_payer", "bool | None", "Payer/receiver orientation when applicable", "None"),
            FieldDef("frequency", "Frequency", "Coupon frequency", "Frequency.QUARTERLY"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("rate_index", "str | None", "Forecast curve key", "None"),
            FieldDef("calendar_name", "str | None", "Calendar name for generated schedules", "None"),
            FieldDef("business_day_adjustment", "str | None", "Business-day adjustment convention", "None"),
            FieldDef("n_paths", "int", "Monte Carlo samples per caplet", "20000"),
            FieldDef("seed", "int", "Monte Carlo random seed", "42"),
            FieldDef("model", "str | None", "Cap/floor model override", "None"),
            FieldDef("shift", "float | None", "Shift for shifted-Black pricing", "None"),
            FieldDef("sabr", "dict[str, float] | None", "SABR parameter bundle", "None"),
            FieldDef("model_time_day_count", "str | None", "Optional Monte Carlo model-clock assertion", "None"),
        ],
    ),
    "callable_bond": SpecSchema(
        class_name="CallableBondPayoff",
        spec_name="CallableBondSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Face value / notional"),
            FieldDef("coupon", "float", "Annual coupon rate"),
            FieldDef("start_date", "date", "Bond issue / settlement date"),
            FieldDef("end_date", "date", "Maturity date"),
            FieldDef("call_dates", "tuple[date, ...]", "Ordered callable exercise dates"),
            FieldDef("call_price", "float", "Call price (typically par)", "100.0"),
            FieldDef("frequency", "Frequency", "Coupon frequency", "Frequency.SEMI_ANNUAL"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "puttable_bond": SpecSchema(
        class_name="PuttableBondPayoff",
        spec_name="PuttableBondSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Face value / notional"),
            FieldDef("coupon", "float", "Annual coupon rate"),
            FieldDef("start_date", "date", "Bond issue / settlement date"),
            FieldDef("end_date", "date", "Maturity date"),
            FieldDef("put_dates", "tuple[date, ...]", "Ordered put exercise dates"),
            FieldDef("put_price", "float", "Put price (typically par)", "100.0"),
            FieldDef("frequency", "Frequency", "Coupon frequency", "Frequency.SEMI_ANNUAL"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "barrier_option": SpecSchema(
        class_name="BarrierOptionPayoff",
        spec_name="BarrierOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("barrier", "float", "Barrier level"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("barrier_type", "str", "Type: 'up_and_out', 'down_and_out', 'up_and_in', 'down_and_in'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("rebate", "float", "Cash rebate paid when the barrier event knocks out", "0.0"),
            FieldDef("observations_per_year", "int | None", "Discrete monitoring frequency per year; None derives from n_steps", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "heston_option": SpecSchema(
        class_name="HestonOptionPayoff",
        spec_name="HestonOptionSpec",
        requirements=["discount_curve", "model_parameters", "spot"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares", "1.0"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "digital_option": SpecSchema(
        class_name="DigitalOptionPayoff",
        spec_name="DigitalOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / payout multiplier"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Digital strike"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("payout_type", "str", "Digital payout type", "'cash_or_nothing'"),
            FieldDef("cash_payoff", "float", "Cash amount paid when the option finishes in the money", "1.0"),
            FieldDef("dividend_yield", "float", "Continuous underlier dividend yield", "0.0"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "lookback_option": SpecSchema(
        class_name="LookbackOptionPayoff",
        spec_name="LookbackOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Lookback strike"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("lookback_type", "str", "Lookback style", "'fixed_strike'"),
            FieldDef("monitoring_style", "str", "Monitoring style", "'continuous'"),
            FieldDef("running_extreme", "float | None", "Observed running max/min aligned with option type", "None"),
            FieldDef("dividend_yield", "float | None", "Continuous underlier dividend yield override", "None"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "80000"),
            FieldDef("n_steps", "int", "Exact uniform transition steps", "96"),
            FieldDef("seed", "int | None", "Monte Carlo random seed", "42"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "chooser_option": SpecSchema(
        class_name="ChooserOptionPayoff",
        spec_name="ChooserOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("choose_date", "date", "Chooser decision date"),
            FieldDef("call_expiry_date", "date", "Call expiry date"),
            FieldDef("put_expiry_date", "date", "Put expiry date"),
            FieldDef("call_strike", "float", "Call strike"),
            FieldDef("put_strike", "float", "Put strike"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "compound_option": SpecSchema(
        class_name="CompoundOptionPayoff",
        spec_name="CompoundOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("outer_expiry_date", "date", "Outer option expiry date"),
            FieldDef("inner_expiry_date", "date", "Inner option expiry date"),
            FieldDef("outer_strike", "float", "Outer option strike"),
            FieldDef("inner_strike", "float", "Inner option strike"),
            FieldDef("outer_option_type", "str", "Outer option type: 'call' or 'put'", "'call'"),
            FieldDef("inner_option_type", "str", "Inner option type: 'call' or 'put'", "'call'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "cliquet_option": SpecSchema(
        class_name="CliquetOptionPayoff",
        spec_name="CliquetOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("expiry_date", "date", "Final cliquet expiry date"),
            FieldDef("observation_dates", "tuple[date, ...]", "Ordered reset observation dates"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("local_cap", "float | None", "Per-reset return cap", "None"),
            FieldDef("local_floor", "float | None", "Per-reset return floor", "None"),
            FieldDef("global_cap", "float | None", "Cap on the accumulated reset return", "None"),
            FieldDef("global_floor", "float | None", "Floor on the accumulated reset return", "None"),
            FieldDef("time_day_count", "DayCountConvention", "Time measure for reset intervals", "DayCountConvention.ACT_365"),
            FieldDef("quadrature_order", "int", "Gauss-Hermite quadrature order for capped/floored analytical cliquets", "21"),
            FieldDef("max_quadrature_nodes", "int", "Maximum tensor quadrature nodes before failing closed", "2000000"),
            FieldDef("n_paths", "int", "Monte Carlo path count for comparison runs", "120000"),
            FieldDef("seed", "int | None", "Monte Carlo random seed", "42"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.THIRTY_E_360"),
        ],
    ),
    "variance_swap": SpecSchema(
        class_name="VarianceSwapPayoff",
        spec_name="VarianceSwapSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Variance notional"),
            FieldDef("spot", "float", "Current spot level"),
            FieldDef("strike_variance", "float", "Variance strike"),
            FieldDef("expiry_date", "date", "Variance swap maturity date"),
            FieldDef("realized_variance", "float", "Realized variance accrued to the valuation date", "0.0"),
            FieldDef("annualization_convention", "str", "Realized-variance annualization convention", "'per_year'"),
            FieldDef("dividend_yield", "float | None", "Continuous underlier dividend yield override", "None"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "60000"),
            FieldDef("n_steps", "int", "Exact uniform realized-variance observation steps", "252"),
            FieldDef("seed", "int | None", "Monte Carlo random seed", "42"),
            FieldDef("replication_strikes", "str | None", "Comma-separated strike grid for variance-replication parity checks", "None"),
            FieldDef("replication_volatilities", "str | None", "Comma-separated volatility grid aligned with replication_strikes", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "asian_option": SpecSchema(
        class_name="AsianOptionPayoff",
        spec_name="AsianOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("averaging_type", "str", "Averaging: 'arithmetic' or 'geometric'", "'arithmetic'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("n_observations", "int", "Number of averaging observations", "12"),
            FieldDef("observation_dates", "tuple[date, ...]", "Explicit averaging observation dates", "()"),
            FieldDef("dividend_yield", "float", "Continuous underlier dividend yield", "0.0"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "50000"),
            FieldDef("n_steps", "int | None", "Uniform Monte Carlo steps; inferred exactly when omitted", "None"),
            FieldDef("max_grid_steps", "int", "Maximum exact-grid search bound", "4096"),
            FieldDef("seed", "int | None", "Monte Carlo random seed", "42"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "autocallable": SpecSchema(
        class_name="AutocallablePayoff",
        spec_name="AutocallableSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Autocallable notional", "100.0"),
            FieldDef("spot", "float", "Current underlier spot", "100.0"),
            FieldDef("initial_spot", "float", "Initial underlier fixing used for barrier ratios", "100.0"),
            FieldDef("expiry_date", "date", "Final maturity date"),
            FieldDef("observation_times", "tuple[float, ...]", "Observation times in years", "(0.25, 0.5, 0.75, 1.0)"),
            FieldDef("autocall_barrier", "float", "Autocall barrier as absolute level or ratio", "1.0"),
            FieldDef("protection_barrier", "float", "Terminal protection barrier as absolute level or ratio", "0.7"),
            FieldDef("coupon_rate", "float", "Annual coupon rate", "0.08"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "50000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "252"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "basket_option": SpecSchema(
        class_name="BasketOptionPayoff",
        spec_name="BasketOptionSpec",
        requirements=["discount_curve", "spot"],
        fields=[
            FieldDef("notional", "float", "Notional / number of basket units"),
            FieldDef("underliers", "str", "Comma-separated basket underlier names"),
            FieldDef("spots", "str", "Comma-separated current spots aligned to underliers"),
            FieldDef("strike", "float", "Basket strike"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("weights", "str | None", "Comma-separated basket weights aligned to underliers", "None"),
            FieldDef("vols", "str | None", "Comma-separated volatilities aligned to underliers", "None"),
            FieldDef("correlation", "str", "Correlation matrix encoded as semicolon-separated rows"),
            FieldDef("dividend_yields", "str | None", "Comma-separated dividend yields aligned to underliers", "None"),
            FieldDef("basket_style", "str", "Payoff style: 'weighted_sum', 'spread', 'best_of', or 'worst_of'", "'weighted_sum'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("averaging_type", "str | None", "Optional averaging style: None, 'arithmetic', or 'geometric'", "None"),
            FieldDef("n_observations", "int | None", "Optional number of observation dates for averaging or autocall logic", "None"),
            FieldDef("barrier_level", "float | None", "Optional basket-level barrier", "None"),
            FieldDef("barrier_direction", "str | None", "Optional barrier direction: 'up' or 'down'", "None"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "40000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "1"),
            FieldDef("seed", "int", "Monte Carlo random seed", "42"),
            FieldDef("mc_method", "str", "Monte Carlo discretization method", "'exact'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "rainbow_option": SpecSchema(
        class_name="RainbowOptionPayoff",
        spec_name="RainbowOptionSpec",
        requirements=[],
        fields=[
            FieldDef("notional", "float", "Option notional", "1.0"),
            FieldDef("underliers", "str", "Comma-separated underlier names"),
            FieldDef("spots", "str", "Comma-separated current spots aligned to underliers"),
            FieldDef("strike", "float", "Basket strike"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("vols", "str", "Comma-separated volatilities aligned to underliers"),
            FieldDef("correlation", "str", "Correlation matrix encoded as semicolon-separated rows"),
            FieldDef("dividend_yields", "str | None", "Comma-separated carry/dividend yields", "None"),
            FieldDef("basket_style", "str", "Basket payoff style", "'best_of'"),
            FieldDef("option_type", "str", "Option type", "'call'"),
            FieldDef("observation_dates", "tuple[date, ...] | None", "Ordered observation dates", "None"),
            FieldDef("exercise_dates", "tuple[date, ...] | None", "Ordered Bermudan exercise dates", "None"),
            FieldDef("risk_free_rate", "float | None", "Flat risk-free rate used by the proof task", "None"),
            FieldDef("n_paths", "int", "Monte Carlo path count for compatibility proof runs", "4096"),
            FieldDef("n_steps", "int", "Monte Carlo time steps for compatibility proof runs", "96"),
            FieldDef("seed", "int | None", "Monte Carlo random seed", "42"),
            FieldDef("lattice_n_steps", "int", "Product-state lattice steps for compatibility proof runs", "48"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "cdo": SpecSchema(
        class_name="CDOTranchePayoff",
        spec_name="CDOTrancheSpec",
        requirements=["discount_curve", "credit_curve"],
        fields=[
            FieldDef("notional", "float", "Tranche notional"),
            FieldDef("n_names", "int", "Number of names in reference portfolio"),
            FieldDef("attachment", "float", "Attachment point (e.g. 0.03 for 3%)"),
            FieldDef("detachment", "float", "Detachment point (e.g. 0.07 for 7%)"),
            FieldDef("end_date", "date", "Protection end date"),
            FieldDef("correlation", "float", "Default correlation", "0.3"),
            FieldDef("recovery", "float", "Recovery rate", "0.4"),
            FieldDef("degrees_of_freedom", "float", "Student-t copula degrees of freedom", "5.0"),
            FieldDef("n_paths", "int", "Student-t Monte Carlo path count", "40000"),
            FieldDef("seed", "int | None", "Student-t Monte Carlo random seed", "42"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
        ],
    ),
    "credit_loss_distribution": SpecSchema(
        class_name="CreditLossDistributionPayoff",
        spec_name="CreditLossDistributionSpec",
        requirements=["discount_curve", "credit_curve"],
        fields=[
            FieldDef("notional", "float", "Portfolio notional used to scale discounted expected loss", "100_000_000.0"),
            FieldDef("n_names", "int", "Number of names in the reference portfolio", "100"),
            FieldDef("end_date", "date", "Loss horizon end date"),
            FieldDef("correlation", "float", "Portfolio default correlation", "0.3"),
            FieldDef("recovery", "float", "Portfolio recovery rate", "0.4"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
        ],
    ),
    "nth_to_default": SpecSchema(
        class_name="NthToDefaultPayoff",
        spec_name="NthToDefaultSpec",
        requirements=["discount_curve", "credit_curve"],
        fields=[
            FieldDef("notional", "float", "Protection notional"),
            FieldDef("n_names", "int", "Number of names in basket"),
            FieldDef("n_th", "int", "Which default triggers (1=first, 2=second, etc.)"),
            FieldDef("basket_names", "tuple[str, ...]", "Ordered unique reference-entity identifiers", "()"),
            FieldDef("basket_weights", "tuple[float, ...]", "Name-aligned fractions of total basket notional; explicit weights sum to 1", "()"),
            FieldDef("end_date", "date", "Protection end date"),
            FieldDef("correlation", "float", "Default correlation", "0.3"),
            FieldDef("recovery", "float", "Recovery rate", "0.4"),
            FieldDef("spread", "float | None", "Representative decimal annual market credit-spread quote; not a running coupon", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("n_paths", "int", "Monte Carlo path count", "250_000"),
            FieldDef("seed", "int", "Monte Carlo random seed", "42"),
        ],
    ),
    "bermudan_swaption": SpecSchema(
        class_name="BermudanSwaptionPayoff",
        spec_name="BermudanSwaptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional amount"),
            FieldDef("strike", "float", "Strike rate"),
            FieldDef("exercise_dates", "tuple[date, ...]", "Ordered Bermudan exercise dates"),
            FieldDef("swap_end", "date", "Underlying swap end date"),
            FieldDef("swap_frequency", "Frequency", "Swap frequency", "Frequency.SEMI_ANNUAL"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("rate_index", "str | None", "Forecast curve key", "None"),
            FieldDef("is_payer", "bool", "True=payer, False=receiver", "True"),
        ],
    ),
    "physical_bermudan_swaption": SpecSchema(
        class_name="PhysicalBermudanSwaptionPayoff",
        spec_name="PhysicalBermudanSwaptionSpec",
        requirements=["discount_curve", "forward_curve", "model_parameters"],
        fields=[
            FieldDef("notional", "float", "Swap notional"),
            FieldDef("fixed_rate", "float", "Authored fixed-leg coupon rate"),
            FieldDef("exercise_dates", "tuple[date, ...]", "Ordered Bermudan exercise dates"),
            FieldDef(
                "exercise_to_swap_start",
                "tuple[tuple[date, date], ...]",
                "Explicit exercise-date to co-terminal swap-start mapping",
            ),
            FieldDef("swap_maturity", "date", "Common maturity of every co-terminal swap tail"),
            FieldDef("payer_receiver", "str", "Swaption orientation: payer or receiver"),
            FieldDef("settlement_type", "str", "Settlement type; must be physical"),
            FieldDef("currency", "str", "Swap currency"),
            FieldDef("discount_curve_id", "str", "Exact named discount curve"),
            FieldDef("forecast_curve_id", "str", "Exact named floating-leg forecast curve"),
            FieldDef(
                "hull_white_parameter_source",
                "str",
                "Exact named Hull-White one-factor parameter set",
            ),
            FieldDef("fixed_frequency", "str", "Fixed-leg payment frequency"),
            FieldDef("fixed_day_count", "str", "Fixed-leg day-count convention"),
            FieldDef("fixed_calendar_name", "str", "Fixed-leg business calendar"),
            FieldDef(
                "fixed_business_day_adjustment",
                "str",
                "Fixed-leg business-day adjustment",
            ),
            FieldDef("fixed_stub_rule", "str", "Fixed-leg stub rule"),
            FieldDef("fixed_roll_convention", "str", "Fixed-leg roll convention"),
            FieldDef(
                "fixed_payment_lag_business_days",
                "int",
                "Fixed-leg payment lag in business days",
            ),
            FieldDef("floating_frequency", "str", "Floating-leg payment frequency"),
            FieldDef("floating_day_count", "str", "Floating-leg day-count convention"),
            FieldDef("floating_calendar_name", "str", "Floating-leg business calendar"),
            FieldDef(
                "floating_business_day_adjustment",
                "str",
                "Floating-leg business-day adjustment",
            ),
            FieldDef("floating_stub_rule", "str", "Floating-leg stub rule"),
            FieldDef("floating_roll_convention", "str", "Floating-leg roll convention"),
            FieldDef(
                "floating_fixing_lag_business_days",
                "int",
                "Floating-leg fixing lag in business days",
            ),
            FieldDef(
                "floating_reset_lag_business_days",
                "int",
                "Floating-leg reset lag in business days",
            ),
            FieldDef(
                "floating_payment_lag_business_days",
                "int",
                "Floating-leg payment lag in business days",
            ),
            FieldDef("floating_rate_index", "str", "Named floating-rate index"),
            FieldDef("floating_compounding", "str", "Floating coupon compounding rule"),
            FieldDef("floating_gearing", "float", "Floating coupon gearing"),
            FieldDef("floating_spread", "float", "Floating coupon decimal spread"),
            FieldDef("model_time_day_count", "str", "Day count used for model times"),
            FieldDef("model_time_calendar_name", "str", "Calendar used for model-time dates"),
            FieldDef(
                "projection_policy",
                "str",
                "Dual-curve projection policy; bounded to static additive forward basis",
            ),
            FieldDef("lattice_steps", "int", "Authored Hull-White lattice step count"),
            FieldDef(
                "lattice_date_tolerance_days",
                "int",
                "Maximum authored-date to lattice-grid mapping error in days",
            ),
        ],
    ),
    "cds": SpecSchema(
        class_name="CDSPayoff",
        spec_name="CDSSpec",
        requirements=["discount_curve", "credit_curve"],
        fields=[
            FieldDef("notional", "float", "Protection notional"),
            FieldDef("spread", "float", "CDS running spread in decimal form (e.g. 0.015 = 150bps, not 150.0)"),
            FieldDef("recovery", "float", "Recovery rate", "0.4"),
            FieldDef("start_date", "date", "Protection start date"),
            FieldDef("end_date", "date", "Protection end date"),
            FieldDef("frequency", "Frequency", "Premium payment frequency", "Frequency.QUARTERLY"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("valuation_date", "date | None", "Valuation date used as the curve-time origin", "None"),
            FieldDef("pricing_method", "str", "Preferred CDS pricing method", "'analytical'"),
        ],
    ),
}

SPECIALIZED_SPECS: dict[str, SpecSchema] = {
    "cds_monte_carlo": SpecSchema(
        class_name="CDSPayoff",
        spec_name="CDSSpec",
        requirements=["discount_curve", "credit_curve"],
        fields=[
            FieldDef("notional", "float", "Protection notional"),
            FieldDef("spread", "float", "CDS running spread in decimal form (e.g. 0.015 = 150bps, not 150.0)"),
            FieldDef("recovery", "float", "Recovery rate", "0.4"),
            FieldDef("start_date", "date", "Protection start date"),
            FieldDef("end_date", "date", "Protection end date"),
            FieldDef("frequency", "Frequency", "Premium payment frequency", "Frequency.QUARTERLY"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_360"),
            FieldDef("valuation_date", "date | None", "Valuation date used as the curve-time origin", "None"),
            FieldDef("pricing_method", "str", "Preferred CDS pricing method", "'monte_carlo'"),
            FieldDef(
                "n_paths",
                "int",
                "Number of Monte Carlo paths for comparison-quality CDS pricing",
                "250000",
            ),
        ],
    ),
    "fx_vanilla_analytical": SpecSchema(
        class_name="FXVanillaAnalyticalPayoff",
        spec_name="FXVanillaOptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface", "fx_rates"],
        fields=[
            FieldDef("notional", "float", "Option notional in foreign units"),
            FieldDef("strike", "float", "Strike in domestic currency per unit of foreign currency"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("fx_pair", "str", "FX quote key such as 'EURUSD'"),
            FieldDef("foreign_discount_key", "str", "Foreign discount curve key such as 'EUR-DISC'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "fx_vanilla_monte_carlo": SpecSchema(
        class_name="FXVanillaMonteCarloPayoff",
        spec_name="FXVanillaOptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface", "fx_rates"],
        fields=[
            FieldDef("notional", "float", "Option notional in foreign units"),
            FieldDef("strike", "float", "Strike in domestic currency per unit of foreign currency"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("fx_pair", "str", "FX quote key such as 'EURUSD'"),
            FieldDef("foreign_discount_key", "str", "Foreign discount curve key such as 'EUR-DISC'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "50000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "252"),
        ],
    ),
    "fx_barrier_option_analytical": SpecSchema(
        class_name="FXBarrierAnalyticalPayoff",
        spec_name="FXBarrierOptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface", "fx_rates"],
        fields=[
            FieldDef("notional", "float", "Option notional in foreign units"),
            FieldDef("strike", "float", "Strike in domestic currency per unit of foreign currency"),
            FieldDef("barrier", "float", "Barrier level in domestic currency per unit of foreign currency"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("fx_pair", "str", "FX quote key such as 'EURUSD'"),
            FieldDef("foreign_discount_key", "str", "Foreign discount curve key such as 'EUR-DISC'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("barrier_type", "str", "Type: 'up_and_out', 'down_and_out', 'up_and_in', 'down_and_in'"),
            FieldDef("monitoring", "str", "Monitoring mode; the FX route supports 'discrete'"),
            FieldDef("rebate", "float", "Cash rebate paid when the barrier event knocks out", "0.0"),
            FieldDef("observations_per_year", "int | None", "Discrete monitoring frequency per year; None derives from n_steps", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "fx_barrier_option_monte_carlo": SpecSchema(
        class_name="FXBarrierMonteCarloPayoff",
        spec_name="FXBarrierOptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface", "fx_rates"],
        fields=[
            FieldDef("notional", "float", "Option notional in foreign units"),
            FieldDef("strike", "float", "Strike in domestic currency per unit of foreign currency"),
            FieldDef("barrier", "float", "Barrier level in domestic currency per unit of foreign currency"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("fx_pair", "str", "FX quote key such as 'EURUSD'"),
            FieldDef("foreign_discount_key", "str", "Foreign discount curve key such as 'EUR-DISC'"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("barrier_type", "str", "Type: 'up_and_out', 'down_and_out', 'up_and_in', 'down_and_in'"),
            FieldDef("monitoring", "str", "Monitoring mode; the FX route supports 'discrete'"),
            FieldDef("rebate", "float", "Cash rebate paid when the barrier event knocks out", "0.0"),
            FieldDef("observations_per_year", "int | None", "Discrete monitoring frequency per year; None uses derived fixed-grid monitoring from n_steps", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "120000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "252"),
            FieldDef("seed", "int", "Monte Carlo RNG seed", "42"),
        ],
    ),
    "american_put_tree": SpecSchema(
        class_name="AmericanPutTreePayoff",
        spec_name="AmericanPutTreeSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Option notional", "1.0"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'put'"),
            FieldDef("exercise_style", "str", "Exercise style for lattice control", "'american'"),
            FieldDef(
                "exercise_dates",
                "tuple[date, ...] | None",
                "Bermudan exercise dates",
                "None",
            ),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("tree_steps", "int", "Tree steps for lattice comparison targets", "800"),
            FieldDef("n_paths", "int", "Monte Carlo paths for LSM comparison targets", "50000"),
            FieldDef("n_steps", "int", "Time steps for LSM/PDE comparison targets", "96"),
            FieldDef("seed", "int", "Monte Carlo random seed", "42"),
            FieldDef("n_x", "int", "PDE spot-grid count", "301"),
            FieldDef("n_t", "int", "PDE time-step count", "400"),
        ],
    ),
    "cev_option": SpecSchema(
        class_name="CEVOptionPayoff",
        spec_name="CEVOptionSpec",
        requirements=["discount_curve"],
        fields=[
            FieldDef("notional", "float", "Option notional", "1.0"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("cev_sigma", "float", "CEV diffusion scale in dS = rSdt + sigma S^beta dW", "3.0"),
            FieldDef("cev_beta", "float", "CEV elasticity beta", "0.5"),
            FieldDef("n_x", "int", "PDE spot-grid count", "401"),
            FieldDef("n_t", "int", "PDE time-step count", "501"),
            FieldDef("tree_steps", "int", "CEV spot-lattice time steps", "2000"),
            FieldDef("tree_grid_size", "int", "CEV spot-lattice grid count", "301"),
        ],
    ),
    "quanto_option_analytical": SpecSchema(
        class_name="QuantoOptionAnalyticalPayoff",
        spec_name="QuantoOptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface", "fx_rates", "spot", "model_parameters"],
        fields=[
            FieldDef("notional", "float", "Option notional in foreign-underlier units"),
            FieldDef("strike", "float", "Strike in payout currency terms"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("fx_pair", "str", "FX quote key such as 'EURUSD'"),
            FieldDef("underlier_id", "str | None", "Exact named underlier spot key", "None"),
            FieldDef("underlier_currency", "str", "Currency of the underlying asset", "'EUR'"),
            FieldDef("domestic_currency", "str", "Payout currency", "'USD'"),
            FieldDef("underlier_vol_surface_key", "str | None", "Exact named underlier implied-vol surface key", "None"),
            FieldDef("fx_vol_surface_key", "str | None", "Exact named FX implied-vol surface key", "None"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("quanto_correlation_key", "str | None", "Key or alias for the underlier/FX correlation input", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "quanto_option_monte_carlo": SpecSchema(
        class_name="QuantoOptionMonteCarloPayoff",
        spec_name="QuantoOptionSpec",
        requirements=["discount_curve", "forward_curve", "black_vol_surface", "fx_rates", "spot", "model_parameters"],
        fields=[
            FieldDef("notional", "float", "Option notional in foreign-underlier units"),
            FieldDef("strike", "float", "Strike in payout currency terms"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("fx_pair", "str", "FX quote key such as 'EURUSD'"),
            FieldDef("underlier_id", "str | None", "Exact named underlier spot key", "None"),
            FieldDef("underlier_currency", "str", "Currency of the underlying asset", "'EUR'"),
            FieldDef("domestic_currency", "str", "Payout currency", "'USD'"),
            FieldDef("underlier_vol_surface_key", "str | None", "Exact named underlier implied-vol surface key", "None"),
            FieldDef("fx_vol_surface_key", "str | None", "Exact named FX implied-vol surface key", "None"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("quanto_correlation_key", "str | None", "Key or alias for the underlier/FX correlation input", "None"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "50000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "252"),
            FieldDef("seed", "int", "Pseudo/QMC randomization seed", "42"),
        ],
    ),
    "european_option_analytical": SpecSchema(
        class_name="EuropeanOptionAnalyticalPayoff",
        spec_name="EuropeanOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("dividend_yield", "float", "Continuous dividend yield", "0.0"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
        ],
    ),
    "european_option_monte_carlo": SpecSchema(
        class_name="EuropeanOptionMonteCarloPayoff",
        spec_name="EuropeanOptionSpec",
        requirements=["discount_curve", "black_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("spot", "float", "Current spot price"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("dividend_yield", "float", "Continuous dividend yield", "0.0"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "50000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "252"),
        ],
    ),
    "european_local_vol_monte_carlo": SpecSchema(
        class_name="EuropeanLocalVolMonteCarloPayoff",
        spec_name="EuropeanLocalVolOptionSpec",
        requirements=["discount_curve", "spot", "local_vol_surface"],
        fields=[
            FieldDef("notional", "float", "Notional / number of shares"),
            FieldDef("strike", "float", "Option strike price"),
            FieldDef("expiry_date", "date", "Option expiry date"),
            FieldDef("option_type", "str", "Option type: 'call' or 'put'", "'call'"),
            FieldDef("day_count", "DayCountConvention", "Day count convention", "DayCountConvention.ACT_365"),
            FieldDef("n_paths", "int", "Number of Monte Carlo paths", "50000"),
            FieldDef("n_steps", "int", "Number of Monte Carlo time steps", "252"),
        ],
    ),
}


_SPECIALIZED_SPEC_ALLOWED_INSTRUMENTS: dict[str, frozenset[str]] = {
    "cds_monte_carlo": frozenset({"", "cds", "credit_default_swap"}),
    "fx_vanilla_analytical": frozenset({"", "european_option"}),
    "fx_vanilla_monte_carlo": frozenset({"", "european_option"}),
    "fx_barrier_option_analytical": frozenset({"", "barrier_option"}),
    "fx_barrier_option_monte_carlo": frozenset({"", "barrier_option"}),
    "american_put_tree": frozenset({"", "american_put"}),
    "cev_option": frozenset({"", "european_option"}),
    "quanto_option_analytical": frozenset({"", "quanto_option"}),
    "quanto_option_monte_carlo": frozenset({"", "quanto_option"}),
    "european_option_analytical": frozenset({"", "european_option"}),
    "european_option_monte_carlo": frozenset({"", "european_option"}),
    "european_local_vol_monte_carlo": frozenset({"", "european_option"}),
}


# ---------------------------------------------------------------------------
# Planning functions
# ---------------------------------------------------------------------------

def plan_build(
    payoff_description: str,
    requirements: set[str],
    model: str = "gpt-5.4-mini",
    instrument_type: str | None = None,
    preferred_method: str | None = None,
    spec_schema_hint: str | None = None,
) -> BuildPlan:
    """Create a build plan. Uses static specs for known instruments."""
    normalized_by_requirement = {
        requirement: normalize_capability_name(requirement)
        for requirement in requirements
    }
    satisfied_canonical, missing_canonical = analyze_gap(requirements)
    satisfied = {
        requirement
        for requirement, canonical in normalized_by_requirement.items()
        if canonical in satisfied_canonical
    }
    missing = {
        requirement
        for requirement, canonical in normalized_by_requirement.items()
        if canonical in missing_canonical
    }

    if missing:
        raise NotImplementedError(
            f"Cannot build payoff: missing capabilities {sorted(missing)}. "
            f"Available: {sorted(satisfied)}"
        )

    return _plan_static(
        payoff_description,
        requirements,
        satisfied,
        missing,
        instrument_type=instrument_type,
        preferred_method=preferred_method,
        spec_schema_hint=spec_schema_hint,
    )


def _plan_static(
    description: str,
    requirements: set[str],
    satisfied: set[str],
    missing: set[str],
    *,
    instrument_type: str | None = None,
    preferred_method: str | None = None,
    spec_schema_hint: str | None = None,
) -> BuildPlan:
    """Static planning with deterministic spec schemas for known instruments."""
    desc_lower = description.lower()
    normalized_requirements = {normalize_capability_name(requirement) for requirement in requirements}
    spec_schema = None
    class_name = None
    module = None

    # Contract-declared spec hint takes priority over regex matching
    if spec_schema_hint:
        _hint_lower = spec_schema_hint.lower().replace(" ", "_")
        if _hint_lower in SPECIALIZED_SPECS:
            spec_schema = SPECIALIZED_SPECS[_hint_lower]
            class_name = spec_schema.class_name
            module_name = class_name.lower().replace("payoff", "")
            module = f"instruments/_agent/{module_name}.py"
        elif _hint_lower in STATIC_SPECS:
            spec_schema = STATIC_SPECS[_hint_lower]
            class_name = spec_schema.class_name
            module_name = class_name.lower().replace("payoff", "")
            module = f"instruments/_agent/{module_name}.py"

    if spec_schema is None:
        specialized = _select_specialized_spec(
            description=description,
            instrument_type=instrument_type,
            normalized_requirements=normalized_requirements,
            preferred_method=preferred_method,
        )
        if specialized is not None:
            spec_schema = specialized
            class_name = spec_schema.class_name
            module_name = class_name.lower().replace("payoff", "")
            module = f"instruments/_agent/{module_name}.py"

    if spec_schema is None and instrument_type:
        # Direct lookup by normalized instrument type (more reliable than text search)
        norm = instrument_type.lower().replace(" ", "_")
        static_key = {
            "credit_default_swap": "cds",
        }.get(norm, norm)
        if static_key in STATIC_SPECS:
            spec_schema = STATIC_SPECS[static_key]
            class_name = spec_schema.class_name
            module_name = class_name.lower().replace("payoff", "")
            module = f"instruments/_agent/{module_name}.py"
        elif norm:
            class_name = "".join(part.capitalize() for part in norm.split("_")) + "Payoff"
            module = f"instruments/_agent/{class_name.lower().replace('payoff', '')}.py"

    if spec_schema is None and class_name is None:
        # Match against STATIC_SPECS — longer keys first to avoid partial matches
        for key in sorted(STATIC_SPECS.keys(), key=len, reverse=True):
            if key.replace("_", " ") in desc_lower or key in desc_lower:
                spec_schema = STATIC_SPECS[key]
                class_name = spec_schema.class_name
                module_name = class_name.lower().replace("payoff", "")
                module = f"instruments/_agent/{module_name}.py"
                break

    if class_name is None:
        fallback_tokens = _fallback_description_tokens(description)
        class_tokens = fallback_tokens[:2] or ["agent", "payoff"]
        class_name = "".join(token.capitalize() for token in class_tokens) + "Payoff"
        module_slug = _fallback_module_slug(fallback_tokens)
        module = f"instruments/_agent/{module_slug}.py"

    step = BuildStep(
        module_path=module,
        description=f"Build {class_name} implementing Payoff protocol",
        acceptance_criteria=(
            "protocol_conformance",
            "non_negativity",
        ),
    )

    return BuildPlan(
        steps=[step],
        description=f"Build plan for: {description}",
        payoff_class_name=class_name,
        requirements=frozenset(requirements),
        satisfied=frozenset(satisfied),
        missing=frozenset(missing),
        spec_schema=spec_schema,
    )


def _fallback_description_tokens(description: str) -> list[str]:
    """Extract stable fallback tokens from a free-form build request."""
    lines = [line.strip() for line in str(description or "").splitlines() if line.strip()]
    candidate = lines[0] if lines else str(description or "")
    candidate = re.sub(r"^\s*build\s+a\s+pricer\s+for\s*:\s*", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"^\s*buildapricerfor\s*:?\s*", "", candidate, flags=re.IGNORECASE)
    tokens = re.findall(r"[A-Za-z0-9]+", candidate)
    if not tokens:
        tokens = re.findall(r"[A-Za-z0-9]+", str(description or ""))
    return [token.lower() for token in tokens]


def _fallback_module_slug(tokens: list[str], *, max_length: int = 72) -> str:
    slug = "_".join(tokens[:8]).strip("_") or "agent_payoff"
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("_")
    return slug or "agent_payoff"


def _select_specialized_spec(
    *,
    description: str,
    instrument_type: str | None,
    normalized_requirements: set[str],
    preferred_method: str | None,
) -> SpecSchema | None:
    """Return a route-aware deterministic schema for common vanilla option families."""
    desc_lower = description.lower()
    normalized_instrument = (instrument_type or "").strip().lower().replace(" ", "_")
    method_hint = _infer_method_hint(desc_lower, preferred_method=preferred_method)
    def _allowed(key: str) -> bool:
        return normalized_instrument in _SPECIALIZED_SPEC_ALLOWED_INSTRUMENTS[key]

    if _allowed("quanto_option_analytical") and (
        normalized_instrument == "quanto_option" or "quanto" in desc_lower
    ):
        if method_hint == "monte_carlo":
            return SPECIALIZED_SPECS["quanto_option_monte_carlo"]
        return SPECIALIZED_SPECS["quanto_option_analytical"]

    if _allowed("cds_monte_carlo") and normalized_instrument in {"cds", "credit_default_swap"}:
        if method_hint == "monte_carlo":
            return SPECIALIZED_SPECS["cds_monte_carlo"]

    if _allowed("fx_barrier_option_analytical") and _looks_like_fx_barrier(
        description,
        desc_lower,
        normalized_requirements,
        normalized_instrument=normalized_instrument,
    ):
        if method_hint == "monte_carlo":
            return SPECIALIZED_SPECS["fx_barrier_option_monte_carlo"]
        return SPECIALIZED_SPECS["fx_barrier_option_analytical"]

    if _allowed("fx_vanilla_analytical") and _looks_like_fx_vanilla(
        description,
        desc_lower,
        normalized_requirements,
    ):
        if method_hint == "monte_carlo":
            return SPECIALIZED_SPECS["fx_vanilla_monte_carlo"]
        return SPECIALIZED_SPECS["fx_vanilla_analytical"]

    if _allowed("american_put_tree") and (
        normalized_instrument == "american_put"
        or ("american" in desc_lower and "put" in desc_lower)
    ):
        return SPECIALIZED_SPECS["american_put_tree"]

    if _allowed("cev_option") and "cev" in desc_lower:
        return SPECIALIZED_SPECS["cev_option"]

    if _allowed("european_local_vol_monte_carlo") and (
        "local vol" in desc_lower or "local_vol_surface" in normalized_requirements
    ):
        if normalized_instrument == "european_option" or "european" in desc_lower:
            return SPECIALIZED_SPECS["european_local_vol_monte_carlo"]

    if _allowed("european_option_analytical") and (
        normalized_instrument == "european_option"
        or ("european" in desc_lower and "option" in desc_lower)
    ):
        if method_hint == "monte_carlo":
            return SPECIALIZED_SPECS["european_option_monte_carlo"]
        return SPECIALIZED_SPECS["european_option_analytical"]

    return None


def _looks_like_fx_vanilla(
    description: str,
    desc_lower: str,
    normalized_requirements: set[str],
) -> bool:
    """Whether the build request clearly targets a vanilla FX option route."""
    if {"fx_rates", "forward_curve"} <= normalized_requirements:
        return True
    fx_tokens = ("fx option", "fx vanilla", "forex option", "garman-kohlhagen", "garman kohlhagen")
    if any(token in desc_lower for token in fx_tokens):
        return True
    return any(re.fullmatch(r"[A-Z]{6}", token) for token in re.findall(r"\b[A-Za-z]{6}\b", description))


def _looks_like_fx_barrier(
    description: str,
    desc_lower: str,
    normalized_requirements: set[str],
    *,
    normalized_instrument: str,
) -> bool:
    """Whether the build request clearly targets an FX option with a barrier event."""
    has_fx = (
        {"fx_rates", "forward_curve"} <= normalized_requirements
        or "fx" in desc_lower
        or "foreign discount" in desc_lower
        or any(re.fullmatch(r"[A-Z]{6}", token) for token in re.findall(r"\b[A-Za-z]{6}\b", description))
    )
    has_barrier = (
        normalized_instrument == "barrier_option"
        or "barrier" in desc_lower
        or "knock-in" in desc_lower
        or "knock in" in desc_lower
        or "knock-out" in desc_lower
        or "knock out" in desc_lower
    )
    return bool(has_fx and has_barrier)


def _infer_method_hint(desc_lower: str, *, preferred_method: str | None = None) -> str | None:
    """Infer the preferred route family from the build description."""
    if preferred_method:
        normalized = preferred_method.strip().lower().replace("-", "_").replace(" ", "_")
        if normalized in {"monte_carlo", "mc"}:
            return "monte_carlo"
        if normalized in {"rate_tree", "tree", "lattice"}:
            return "rate_tree"
        if normalized in {"analytical", "garman_kohlhagen", "gk_analytical"}:
            return "analytical"
    preferred_match = re.search(r"preferred method family:\s*([a-zA-Z_]+)", desc_lower)
    if preferred_match:
        return preferred_match.group(1).strip().lower()
    if "implementation target" in desc_lower and "mc" in desc_lower:
        return "monte_carlo"
    if "monte carlo" in desc_lower or " monte_carlo" in desc_lower:
        return "monte_carlo"
    if "rate_tree" in desc_lower or re.search(r"\b(?:rate[_ ]tree|binomial tree|tree|lattice)\b", desc_lower):
        return "rate_tree"
    if "analytical" in desc_lower or "garman_kohlhagen" in desc_lower:
        return "analytical"
    return None
