"""Bounded, declared analytics over an already-bound comparison payoff.

This is task orchestration, not a pricing adapter or an independent oracle.
The callable duration identity delegates both computations to public measures.
"""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any


def callable_duration_contract() -> dict[str, Any]:
    """Return the admitted same-payoff, constant-zero-OAS duration contract."""
    return {
        "profile": "callable_same_payoff_duration_v1",
        "output_name": "effective_duration",
        "output_unit": "years",
        "tolerance_unit": "percent_of_reference_duration",
        "bump_bps": 25.0,
        "market_price": None,
        "constant_oas_bps": 0.0,
        "risk_coordinate": "parallel_continuously_compounded_discount_zero_rate",
        "shock_convention": "symmetric_up_down",
        "denominator": "2_times_bump_decimal_times_current_callable_holder_pv",
        "derivative_method": "finite_difference",
        "forward_policy": "rederive_default_preserve_named_forecast_curves",
        "model_policy": "preserve_parameters_recalibrate_tree",
        "reference_role": "same_payoff_same_model_identity_not_independent_oracle",
        "measures": {
            "oas_bump_duration": "OASDuration",
            "same_payoff_parallel_duration": "Duration",
        },
    }


def _check_anchor_value(value: Any) -> None:
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value) or value <= 0.0
    ):
        raise ValueError("Duration anchor must be a finite positive non-boolean holder PV")


def price_callable_duration_anchor(payoff, market_state, *, fixture: Mapping[str, Any]):
    """Price the bound T89 payoff under the admitted fixture's USD holder-PV contract."""
    from trellis.analytics.result import ScalarRiskMeasureOutput
    from trellis.engine.payoff_pricer import price_payoff

    value = price_payoff(payoff, market_state)
    _check_anchor_value(value)
    # Preserve any evidence returned by the underlying evaluator. Only the
    # built-in scalar PV path derives its reporting terms from the fixture.
    if hasattr(value, "metadata"):
        validated_callable_anchor_price(value)
        return value
    return ScalarRiskMeasureOutput(value, metadata={
        "status": "passed", "unit": fixture["output_unit"],
        "output_unit": fixture["output_unit"], "output_currency": fixture["output_currency"],
        "valuation_measure": fixture["valuation_measure"],
    })


def validated_callable_anchor_price(value: Any) -> float:
    """Require complete price evidence before extracting the denominator."""
    _check_anchor_value(value)
    metadata = getattr(value, "metadata", None)
    if not isinstance(metadata, Mapping) or any(
        metadata.get(key) != expected
        for key, expected in (
            ("status", "passed"), ("unit", "currency_amount"),
            ("output_unit", "currency_amount"), ("output_currency", "USD"),
            ("valuation_measure", "holder_present_value"),
        )
    ):
        raise ValueError("Duration anchor has invalid price units or failed status")
    return float(value)


def _require_duration_evidence(
    metadata: Any, *, measure: str, bump_bps: float, anchor_price: float,
) -> None:
    """Check the same producer evidence at execution and report ingestion."""
    expected = {
        "measure": measure, "unit": "years", "output_unit": "years", "status": "passed",
        "derivative_method": "finite_difference",
        "resolved_derivative_method": "parallel_curve_bump",
        "derivative_method_category": "finite_difference_bump",
        "bump_bps": bump_bps, "anchor_price": anchor_price,
    }
    if measure == "OASDuration":
        expected.update(constant_oas_bps=0.0, market_price=None)
    if not isinstance(metadata, Mapping):
        raise ValueError("effective_duration requires producer execution metadata")
    for key, expected_value in expected.items():
        actual = metadata.get(key)
        if isinstance(expected_value, (int, float)) and (
            isinstance(actual, bool) or not isinstance(actual, (int, float))
        ):
            raise ValueError(f"effective_duration requires numeric {key}")
        if key not in metadata or actual != expected_value:
            raise ValueError(f"effective_duration has missing or invalid {key}")


def evaluate_comparison_analytics(
    payoff, market_state, *, target_id: str, contract: Mapping[str, Any],
    anchor_price: float,
) -> dict[str, dict[str, Any]]:
    """Execute the declared measure without substituting a price comparison."""
    from trellis.analytics.measures import Duration, OASDuration
    from trellis.analytics.result import ScalarRiskMeasureOutput

    if dict(contract) != callable_duration_contract():
        raise ValueError("Unsupported comparison analytics contract")
    anchor_price = validated_callable_anchor_price(anchor_price)
    measure_name = contract["measures"][target_id]
    bump_bps = float(contract["bump_bps"])
    measure = (
        OASDuration(market_price=None, bump_bps=bump_bps)
        if measure_name == "OASDuration"
        else Duration(bump_bps=bump_bps)
    )
    value = measure.compute(
        payoff, market_state, base_price=anchor_price,
        _cache={"base_price": anchor_price},
    )
    if not isinstance(value, ScalarRiskMeasureOutput) or not math.isfinite(value):
        raise ValueError("effective_duration requires a finite structured measure output")
    metadata = dict(value.metadata)
    _require_duration_evidence(
        metadata, measure=measure_name, bump_bps=bump_bps, anchor_price=anchor_price,
    )
    # Only task-owned annotations are added; measure execution evidence is not
    # manufactured or overwritten when a numeric value happens to agree.
    metadata.update({
        "denominator": contract["denominator"],
        "risk_coordinate": contract["risk_coordinate"],
        "reference_role": contract["reference_role"],
    })
    return {"effective_duration": {
        "value": float(value), "unit": "years", "status": "passed", "metadata": metadata,
    }}


def validated_comparison_analytics_values(
    payload: Mapping[str, Any], *, target_id: str, contract: Mapping[str, Any],
    anchor_price: float,
) -> tuple[dict[str, float], dict[str, dict[str, Any]]]:
    """Check required value, unit and execution evidence before scalar extraction."""
    if not isinstance(payload, Mapping) or set(payload) != {"effective_duration"}:
        raise ValueError("Missing required effective_duration output")
    output = payload["effective_duration"]
    if not isinstance(output, Mapping) or output.get("unit") != "years":
        raise ValueError("effective_duration must be reported in years")
    if output.get("status") != "passed":
        raise ValueError("effective_duration output did not pass")
    value = output.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("effective_duration must be finite and numeric")
    metadata = output.get("metadata")
    _require_duration_evidence(
        metadata, measure=contract["measures"][target_id], bump_bps=contract["bump_bps"],
        anchor_price=validated_callable_anchor_price(anchor_price),
    )
    expected = {
        "denominator": contract["denominator"],
        "risk_coordinate": contract["risk_coordinate"],
        "reference_role": contract["reference_role"],
    }
    if any(
        key not in metadata or metadata[key] != expected_value
        for key, expected_value in expected.items()
    ):
        raise ValueError("effective_duration execution metadata does not match its contract")
    return {"effective_duration": float(value)}, {"effective_duration": {
        **dict(metadata), "unit": "years", "status": "passed",
    }}
