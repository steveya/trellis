"""Typed semantic-contract schema for family-name-free synthesis."""

from __future__ import annotations

import dataclasses
import math
from numbers import Real
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType
from typing import Any, Callable, Mapping
import re

import yaml

from trellis.agent.knowledge.methods import normalize_method
from trellis.agent.semantic_concepts import (
    get_semantic_concept_definition,
    semantic_concept_summary,
)
from trellis.agent.semantic_tokens import (
    EVENT_TRIGGERED_TWO_LEGGED_CONTRACT_FAMILY,
    SCHEDULED_LEG_OBLIGATION_ID,
    SCHEDULED_LEG_PLUS_TRIGGER_LEG_RULE,
    SCHEDULED_PAYMENTS_AND_TRIGGER_SETTLEMENT_RULE,
    TRIGGER_LEG_OBLIGATION_ID,
)
from trellis.core.capabilities import normalize_capability_name


def _tuple(values) -> tuple[str, ...]:
    """Return a deduplicated tuple preserving input order."""
    if not values:
        return ()
    result: list[str] = []
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def _freeze_mapping(mapping: MappingProxyType | dict[str, object] | None) -> MappingProxyType:
    """Convert a mutable dict (or None) into a read-only MappingProxyType for use in frozen dataclasses."""
    return MappingProxyType(dict(mapping or {}))


def _string_list(values) -> list[str]:
    """Normalize a sequence into YAML-safe string lists."""
    return [str(value).strip() for value in _tuple(values)]


def _yaml_safe_value(value):
    """Project MappingProxyType-heavy values onto YAML-safe primitives."""
    if not isinstance(value, type) and dataclasses.is_dataclass(value):
        result = {}
        for field in dataclasses.fields(value):
            item = getattr(value, field.name)
            if item is None or item == "" or item == ():
                continue
            result[field.name] = _yaml_safe_value(item)
        return result
    if isinstance(value, MappingProxyType):
        value = dict(value)
    if isinstance(value, Mapping):
        return {
            str(key): _yaml_safe_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_yaml_safe_value(item) for item in value]
    return value


def _semantic_family_key(semantic_id: str, *, exercise_style: str | None = None) -> str:
    """Return the registered family key for a semantic family and optional variant."""
    normalized_semantic_id = str(semantic_id or "").strip()
    normalized_exercise = str(exercise_style or "").strip().lower()
    variant_keys = _SEMANTIC_FAMILY_VARIANT_KEYS.get(normalized_semantic_id)
    if variant_keys is not None and normalized_exercise in variant_keys:
        return variant_keys[normalized_exercise]
    return normalized_semantic_id


_SEMANTIC_FAMILY_VARIANT_KEYS = MappingProxyType(
    {
        "rate_style_swaption": MappingProxyType(
            {
                "european": "rate_style_swaption:european",
                "bermudan": "rate_style_swaption:bermudan",
            }
        ),
    }
)


def _method_surface_definition(
    method: str,
    *,
    target_modules: tuple[str, ...] | list[str] = (),
    primitive_families: tuple[str, ...] | list[str] = (),
    adapter_obligations: tuple[str, ...] | list[str] = (),
    spec_schema_hints: tuple[str, ...] | list[str] = (),
) -> SemanticMethodSurfaceDefinition:
    """Build one immutable semantic family/method surface definition."""
    return SemanticMethodSurfaceDefinition(
        method=normalize_method(method),
        target_modules=_tuple(target_modules),
        primitive_families=_tuple(primitive_families),
        adapter_obligations=_tuple(adapter_obligations),
        spec_schema_hints=_tuple(spec_schema_hints),
    )


def _family_definition(
    *,
    family_key: str,
    semantic_id: str,
    candidate_methods: tuple[str, ...] | list[str],
    default_preferred_method: str | None = None,
    method_surfaces: tuple[SemanticMethodSurfaceDefinition, ...] | list[SemanticMethodSurfaceDefinition] = (),
) -> SemanticFamilyDefinition:
    """Build one immutable semantic family definition."""
    surfaces = {
        surface.method: surface
        for surface in method_surfaces
    }
    return SemanticFamilyDefinition(
        family_key=family_key,
        semantic_id=semantic_id,
        candidate_methods=_tuple(candidate_methods),
        default_preferred_method=normalize_method(default_preferred_method) if default_preferred_method else None,
        method_surfaces=MappingProxyType(dict(surfaces)),
    )


def _build_semantic_family_registry() -> MappingProxyType:
    """Return the immutable semantic family and method-surface registry."""
    definitions = (
        _family_definition(
            family_key="terminal_basket_option",
            semantic_id="terminal_basket_option",
            candidate_methods=("analytical", "monte_carlo"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.models.resolution.terminal_basket",
                        "trellis.models.analytical.terminal_basket",
                        "trellis.models.payoffs",
                    ),
                    primitive_families=("analytical_black76",),
                    adapter_obligations=(
                        "resolve_two_asset_terminal_basket_inputs",
                        "bind_stulz_extremum_kernel",
                        "apply_notional_once",
                    ),
                    spec_schema_hints=("basket_option",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.models.resolution.terminal_basket",
                        "trellis.models.processes.correlated_gbm",
                        "trellis.models.monte_carlo.engine",
                        "trellis.models.payoffs",
                    ),
                    primitive_families=("monte_carlo_paths",),
                    adapter_obligations=(
                        "resolve_two_asset_terminal_basket_inputs",
                        "bind_exact_correlated_gbm_terminal_state",
                        "bind_terminal_basket_payoff",
                        "apply_notional_once",
                    ),
                    spec_schema_hints=("basket_option",),
                ),
            ),
        ),
        _family_definition(
            family_key="ranked_observation_basket",
            semantic_id="ranked_observation_basket",
            candidate_methods=("monte_carlo",),
            default_preferred_method="monte_carlo",
            method_surfaces=(
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.models.resolution.basket_semantics",
                        "trellis.models.analytical.support",
                        "trellis.models.processes.correlated_gbm",
                        "trellis.models.monte_carlo.engine",
                        "trellis.models.monte_carlo.ranked_observation_payoffs",
                    ),
                    primitive_families=("correlated_basket_monte_carlo",),
                    adapter_obligations=(
                        "resolve_basket_market_and_schedule_semantics",
                        "derive_domestic_rate_from_discount_factor",
                        "construct_correlated_gbm_from_resolved_vectors",
                        "bind_one_engine_grid_to_ranked_snapshot_state",
                        "apply_expiry_discount_and_notional_settlement",
                    ),
                    spec_schema_hints=("basket_option",),
                ),
            ),
        ),
        _family_definition(
            family_key="vanilla_option",
            semantic_id="vanilla_option",
            candidate_methods=("analytical", "rate_tree", "pde_solver", "monte_carlo", "fft_pricing"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=("trellis.models.black",),
                    primitive_families=("analytical_black76",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_terminal_payoff_to_black_kernel",
                    ),
                    spec_schema_hints=("european_option",),
                ),
                _method_surface_definition(
                    "rate_tree",
                    target_modules=("trellis.models.equity_option_tree",),
                    primitive_families=("exercise_lattice",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_terminal_payoff_to_equity_tree_helper",
                    ),
                    spec_schema_hints=("european_option",),
                ),
                _method_surface_definition(
                    "pde_solver",
                    target_modules=("trellis.models.equity_option_pde",),
                    primitive_families=("vanilla_equity_theta_pde",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_terminal_payoff_to_vanilla_pde_helper",
                    ),
                    spec_schema_hints=("european_option",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=("trellis.models.equity_option_monte_carlo",),
                    primitive_families=("monte_carlo_paths",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_terminal_payoff_to_equity_mc_helper",
                    ),
                    spec_schema_hints=("european_option",),
                ),
                _method_surface_definition(
                    "fft_pricing",
                    target_modules=("trellis.models.equity_option_transforms",),
                    primitive_families=("transform_fft",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_terminal_payoff_to_transform_helper",
                    ),
                    spec_schema_hints=("european_option",),
                ),
            ),
        ),
        _family_definition(
            family_key="lookback_option",
            semantic_id="lookback_option",
            candidate_methods=("analytical", "monte_carlo"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.models.resolution.single_state_diffusion",
                        "trellis.core.date_utils",
                        "trellis.core.differentiable",
                        "trellis.models.analytical.support",
                        "trellis.models.analytical.support.probability",
                    ),
                    primitive_families=("analytical_black76",),
                    adapter_obligations=(
                        "resolve_scalar_diffusion_market_inputs",
                        "preserve_fixed_strike_continuous_extremum_semantics",
                        "compose_conze_viswanathan_primitives",
                        "apply_expiry_settlement_discount_and_notional_once",
                    ),
                    spec_schema_hints=("lookback_option",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.models.resolution.single_state_diffusion",
                        "trellis.models.analytical.support",
                        "trellis.models.monte_carlo.transition_state",
                        "trellis.models.processes.gbm",
                        "trellis.models.monte_carlo.engine",
                        "trellis.models.monte_carlo.path_state",
                        "trellis.core.differentiable",
                    ),
                    primitive_families=("monte_carlo_paths",),
                    adapter_obligations=(
                        "resolve_scalar_diffusion_market_inputs",
                        "bind_conditional_bridge_running_extremum",
                        "simulate_exact_gbm_with_state_aware_payoff",
                        "apply_expiry_settlement_discount_and_notional_once",
                    ),
                    spec_schema_hints=("lookback_option",),
                ),
            ),
        ),
        _family_definition(
            family_key="american_option",
            semantic_id="american_option",
            candidate_methods=("rate_tree", "pde_solver", "monte_carlo"),
            default_preferred_method="rate_tree",
            method_surfaces=(
                _method_surface_definition(
                    "rate_tree",
                    target_modules=("trellis.models.equity_option_tree",),
                    primitive_families=("exercise_lattice",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_holder_exercise_schedule",
                    ),
                    spec_schema_hints=("american_option",),
                ),
                _method_surface_definition(
                    "pde_solver",
                    target_modules=("trellis.models.equity_option_pde",),
                    primitive_families=("pde_theta_1d",),
                    adapter_obligations=(
                        "resolve_single_underlier_spot",
                        "resolve_discount_curve",
                        "map_holder_exercise_schedule",
                    ),
                    spec_schema_hints=("american_option",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.models.monte_carlo.engine",
                        "trellis.models.monte_carlo.lsm",
                    ),
                    primitive_families=("exercise_monte_carlo",),
                    adapter_obligations=(
                        "derive_exercise_dates_from_schedule_or_time_grid",
                        "build_spot_to_exercise_payoff_callback",
                        "select_continuation_estimator_or_basis",
                    ),
                    spec_schema_hints=("american_option",),
                ),
            ),
        ),
        _family_definition(
            family_key="quanto_option",
            semantic_id="quanto_option",
            candidate_methods=("analytical", "monte_carlo", "qmc"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.models.resolution.quanto",
                        "trellis.models.analytical.support",
                        "trellis.models.black",
                    ),
                    primitive_families=("equity_quanto",),
                    adapter_obligations=(
                        "resolve_underlier_spot",
                        "resolve_fx_rate",
                        "resolve_forward_and_discount_curves",
                        "apply_quanto_adjustment_terms",
                    ),
                    spec_schema_hints=("quanto_option",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.models.resolution.quanto",
                        "trellis.models.analytical.support",
                        "trellis.models.processes.correlated_gbm",
                        "trellis.models.monte_carlo.engine",
                        "trellis.models.monte_carlo.path_state",
                    ),
                    primitive_families=("equity_quanto",),
                    adapter_obligations=(
                        "resolve_underlier_spot",
                        "resolve_fx_rate",
                        "resolve_forward_and_discount_curves",
                        "resolve_joint_underlier_fx_state",
                        "compose_joint_process_engine_and_terminal_payoff",
                    ),
                    spec_schema_hints=("quanto_option",),
                ),
                _method_surface_definition(
                    "qmc",
                    target_modules=(
                        "trellis.models.resolution.quanto",
                        "trellis.models.analytical.support",
                        "trellis.models.processes.correlated_gbm",
                        "trellis.models.monte_carlo.engine",
                        "trellis.models.monte_carlo.path_state",
                        "trellis.models.monte_carlo.variance_reduction",
                    ),
                    primitive_families=("equity_quanto",),
                    adapter_obligations=(
                        "resolve_underlier_spot",
                        "resolve_fx_rate",
                        "resolve_forward_and_discount_curves",
                        "resolve_joint_underlier_fx_state",
                        "compose_joint_process_engine_and_terminal_payoff",
                        "bind_seeded_two_factor_sobol_shocks",
                    ),
                    spec_schema_hints=("quanto_option",),
                ),
            ),
        ),
        _family_definition(
            family_key="callable_bond",
            semantic_id="callable_bond",
            candidate_methods=("rate_tree", "pde_solver"),
            default_preferred_method="rate_tree",
            method_surfaces=(
                _method_surface_definition(
                    "rate_tree",
                    target_modules=(
                        "trellis.models.short_rate_lattice",
                        "trellis.models.short_rate_fixed_income",
                        "trellis.models.trees.algebra",
                    ),
                    primitive_families=("exercise_lattice",),
                    adapter_obligations=(
                        "resolve_call_schedule",
                        "calibrate_rate_tree",
                        "backward_induction_over_call_dates",
                    ),
                    spec_schema_hints=("callable_bond",),
                ),
                _method_surface_definition(
                    "pde_solver",
                    target_modules=("trellis.models.callable_bond_pde",),
                    primitive_families=("pde_theta_1d",),
                    adapter_obligations=(
                        "resolve_call_schedule",
                        "resolve_rate_model_inputs",
                        "backward_valuation_over_call_dates",
                    ),
                    spec_schema_hints=("callable_bond",),
                ),
            ),
        ),
        _family_definition(
            family_key="range_accrual",
            semantic_id="range_accrual",
            candidate_methods=("analytical",),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.models.range_accrual",
                        "trellis.models.contingent_cashflows",
                    ),
                    primitive_families=(),
                    adapter_obligations=(
                        "resolve_discount_and_forward_curves",
                        "bind_fixing_history_for_observation_schedule",
                        "evaluate_coupon_only_when_fixing_is_in_range",
                    ),
                    spec_schema_hints=("range_accrual",),
                ),
            ),
        ),
        _family_definition(
            family_key="rate_style_swaption:european",
            semantic_id="rate_style_swaption",
            candidate_methods=("analytical", "rate_tree", "monte_carlo"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=("trellis.models.rate_style_swaption",),
                    primitive_families=("analytical_black76",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "derive_swaption_exercise_schedule",
                        "map_swaption_to_black_route",
                    ),
                    spec_schema_hints=("swaption",),
                ),
                _method_surface_definition(
                    "rate_tree",
                    target_modules=("trellis.models.rate_style_swaption_tree",),
                    primitive_families=("rate_tree_backward_induction",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "derive_swaption_exercise_schedule",
                        "map_swaption_to_tree_helper",
                    ),
                    spec_schema_hints=("swaption",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=("trellis.models.rate_style_swaption",),
                    primitive_families=("monte_carlo_paths",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "derive_swaption_exercise_schedule",
                        "compile_schedule_into_mc_event_timeline",
                        "map_swaption_to_event_aware_mc_payoff",
                    ),
                    spec_schema_hints=("swaption",),
                ),
            ),
        ),
        _family_definition(
            family_key="rate_style_swaption:bermudan",
            semantic_id="rate_style_swaption",
            candidate_methods=("analytical", "rate_tree"),
            default_preferred_method="rate_tree",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=("trellis.models.rate_style_swaption",),
                    primitive_families=("analytical_black76",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "derive_swaption_exercise_schedule",
                        "map_swaption_to_black_route",
                    ),
                    spec_schema_hints=("bermudan_swaption",),
                ),
                _method_surface_definition(
                    "rate_tree",
                    target_modules=("trellis.models.bermudan_swaption_tree",),
                    primitive_families=("exercise_lattice",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "derive_swaption_exercise_schedule",
                        "map_swaption_to_tree_helper",
                    ),
                    spec_schema_hints=("bermudan_swaption",),
                ),
            ),
        ),
        _family_definition(
            family_key="physical_bermudan_swaption",
            semantic_id="physical_bermudan_swaption",
            candidate_methods=("rate_tree",),
            default_preferred_method="rate_tree",
            method_surfaces=(
                _method_surface_definition(
                    "rate_tree",
                    target_modules=(
                        "trellis.models.hull_white_parameters",
                        "trellis.models.rate_swap_tail",
                        "trellis.models.trees.models",
                        "trellis.models.trees.algebra",
                    ),
                    primitive_families=("physical_bermudan_swaption_lattice",),
                    adapter_obligations=(
                        "preserve_authored_exercise_to_swap_start_mapping",
                        "build_convention_complete_co_terminal_swap_tails",
                        "bind_named_discount_and_forecast_curves",
                        "bind_named_hull_white_parameter_source",
                        "reject_cash_or_annuity_settlement",
                    ),
                    spec_schema_hints=("physical_bermudan_swaption",),
                ),
            ),
        ),
        _family_definition(
            family_key="period_rate_option_strip",
            semantic_id="period_rate_option_strip",
            candidate_methods=("analytical", "monte_carlo"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.instruments.cap",
                        "trellis.models.black",
                    ),
                    primitive_families=("analytical_black76",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "build_caplet_or_floorlet_schedule",
                        "map_period_option_strip_to_black_kernel",
                    ),
                    spec_schema_hints=("period_rate_option_strip",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.instruments.cap",
                        "trellis.models.monte_carlo.engine",
                    ),
                    primitive_families=("monte_carlo_paths",),
                    adapter_obligations=(
                        "resolve_forward_and_discount_curves",
                        "build_caplet_or_floorlet_schedule",
                        "compile_period_option_strip_into_mc_timeline",
                        "reduce_period_option_strip_cashflows",
                    ),
                    spec_schema_hints=("period_rate_option_strip",),
                ),
            ),
        ),
        _family_definition(
            family_key="credit_default_swap",
            semantic_id="credit_default_swap",
            candidate_methods=("analytical", "monte_carlo"),
            default_preferred_method="analytical",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.core.date_utils",
                        "trellis.models.contingent_cashflows",
                    ),
                    primitive_families=("credit_default_swap",),
                    adapter_obligations=(
                        "resolve_event_trigger_and_discount_inputs",
                        "build_period_schedule_and_default_event_grid",
                        "derive_expected_first_event_weights",
                        "assemble_signed_scheduled_and_trigger_legs",
                    ),
                    spec_schema_hints=("credit_default_swap",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.core.date_utils",
                        "trellis.models.contingent_cashflows",
                    ),
                    primitive_families=("credit_default_swap",),
                    adapter_obligations=(
                        "resolve_event_trigger_and_discount_inputs",
                        "build_period_schedule_and_default_event_grid",
                        "sample_persistent_first_event_weights",
                        "assemble_signed_scheduled_and_trigger_legs",
                    ),
                    spec_schema_hints=("credit_default_swap",),
                ),
            ),
        ),
        _family_definition(
            family_key="nth_to_default",
            semantic_id="nth_to_default",
            candidate_methods=("analytical", "monte_carlo", "copula"),
            default_preferred_method="copula",
            method_surfaces=(
                _method_surface_definition(
                    "analytical",
                    target_modules=(
                        "trellis.models.credit_basket_copula",
                        "trellis.models.contingent_cashflows",
                    ),
                    primitive_families=("credit_basket_nth_to_default",),
                    adapter_obligations=(
                        "resolve_name_aligned_basket_credit_inputs",
                        "integrate_terminal_rank_trigger_probability",
                        "reduce_exchangeable_rank_to_expected_exposure",
                        "construct_and_discount_terminal_trigger_settlement",
                    ),
                    spec_schema_hints=("nth_to_default",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.core.differentiable",
                        "trellis.models.credit_basket_copula",
                        "trellis.models.copulas.gaussian",
                        "trellis.models.contingent_cashflows",
                    ),
                    primitive_families=("credit_basket_nth_to_default",),
                    adapter_obligations=(
                        "resolve_name_aligned_basket_credit_inputs",
                        "sample_persistent_correlated_default_times",
                        "reduce_ranked_event_to_expected_exposure",
                        "construct_and_discount_terminal_trigger_settlement",
                    ),
                    spec_schema_hints=("nth_to_default",),
                ),
                _method_surface_definition(
                    "copula",
                    target_modules=(
                        "trellis.models.credit_basket_copula",
                        "trellis.models.contingent_cashflows",
                    ),
                    primitive_families=("credit_basket_nth_to_default",),
                    adapter_obligations=(
                        "resolve_name_aligned_basket_credit_inputs",
                        "integrate_terminal_rank_trigger_probability",
                        "reduce_exchangeable_rank_to_expected_exposure",
                        "construct_and_discount_terminal_trigger_settlement",
                    ),
                    spec_schema_hints=("nth_to_default",),
                ),
            ),
        ),
        _family_definition(
            family_key="credit_basket_tranche",
            semantic_id="credit_basket_tranche",
            candidate_methods=("copula", "monte_carlo"),
            default_preferred_method="copula",
            method_surfaces=(
                _method_surface_definition(
                    "copula",
                    target_modules=(
                        "trellis.models.credit_basket_copula",
                        "trellis.models.copulas.factor",
                        "trellis.models.loss_layers",
                    ),
                    primitive_families=("copula_loss_distribution",),
                    adapter_obligations=(
                        "resolve_basket_credit_curve_and_discount_curve",
                        "preserve_tranche_attachment_and_detachment",
                        "integrate_gaussian_default_count_distribution",
                        "project_homogeneous_pool_loss_through_bounded_layer",
                    ),
                    spec_schema_hints=("cdo",),
                ),
                _method_surface_definition(
                    "monte_carlo",
                    target_modules=(
                        "trellis.models.credit_basket_copula",
                        "trellis.models.copulas.correlation",
                        "trellis.models.copulas.student_t",
                        "trellis.models.loss_layers",
                    ),
                    primitive_families=("copula_loss_distribution",),
                    adapter_obligations=(
                        "resolve_basket_credit_curve_and_discount_curve",
                        "preserve_tranche_attachment_and_detachment",
                        "sample_seeded_student_t_default_times",
                        "project_homogeneous_pool_loss_through_bounded_layer",
                    ),
                    spec_schema_hints=("cdo",),
                ),
            ),
        ),
    )
    return MappingProxyType({definition.family_key: definition for definition in definitions})


_SEMANTIC_FAMILY_REGISTRY: MappingProxyType | None = None


def registered_semantic_family_keys() -> tuple[str, ...]:
    """Return the registered semantic family keys."""
    return tuple(_SEMANTIC_FAMILY_REGISTRY.keys())


def resolve_semantic_family_definition(
    semantic_id: str,
    *,
    exercise_style: str | None = None,
) -> SemanticFamilyDefinition:
    """Return the registered family definition for the semantic family."""
    family_key = _semantic_family_key(semantic_id, exercise_style=exercise_style)
    try:
        return _SEMANTIC_FAMILY_REGISTRY[family_key]
    except KeyError as exc:
        raise ValueError(f"Semantic family `{family_key}` is not registered.") from exc


def resolve_semantic_method_surface(
    semantic_id: str,
    preferred_method: str,
    *,
    exercise_style: str | None = None,
) -> SemanticMethodSurfaceDefinition:
    """Return the registered method surface for one semantic family."""
    definition = resolve_semantic_family_definition(semantic_id, exercise_style=exercise_style)
    normalized_method = normalize_method(preferred_method)
    try:
        return definition.method_surfaces[normalized_method]
    except KeyError as exc:
        gap = _SEMANTIC_METHOD_COMPOSITION_GAPS.get(
            (definition.family_key, normalized_method)
        )
        raise UnsupportedSemanticMethodError(
            family_key=definition.family_key,
            requested_method=normalized_method,
            supported_methods=definition.candidate_methods,
            gap=gap,
        ) from exc


def _resolve_registered_family_surface(
    semantic_id: str,
    *,
    preferred_method: str | None = None,
    exercise_style: str | None = None,
) -> tuple[SemanticFamilyDefinition, SemanticMethodSurfaceDefinition, str]:
    """Return the family definition, chosen method surface, and normalized method."""
    definition = resolve_semantic_family_definition(semantic_id, exercise_style=exercise_style)
    normalized_method = normalize_method(
        preferred_method or definition.default_preferred_method or definition.candidate_methods[0]
    )
    surface = resolve_semantic_method_surface(
        semantic_id,
        normalized_method,
        exercise_style=exercise_style,
    )
    return definition, surface, normalized_method


DEFAULT_PHASE_ORDER = (
    "event",
    "observation",
    "decision",
    "determination",
    "settlement",
    "state_update",
)


@dataclass(frozen=True)
class ConventionEnv:
    """Compact contract-convention environment for semantic contracts."""

    calendar: str = ""
    business_day_convention: str = ""
    day_count_convention: str = ""
    settlement_lag: str = ""
    payment_currency: str = ""
    reporting_currency: str = ""
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticTimeline:
    """Phase-aware contract timeline keyed by role-specific date sets."""

    phase_order: tuple[str, ...] = DEFAULT_PHASE_ORDER
    anchor_dates: tuple[str, ...] = ()
    event_dates: tuple[str, ...] = ()
    observation_dates: tuple[str, ...] = ()
    decision_dates: tuple[str, ...] = ()
    determination_dates: tuple[str, ...] = ()
    settlement_dates: tuple[str, ...] = ()
    state_update_dates: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObservableSpec:
    """One typed observable consumed by contract semantics."""

    observable_id: str
    observable_type: str
    description: str = ""
    source: str = ""
    schedule_role: str = ""
    availability_phase: str = "observation"
    dependencies: tuple[str, ...] = ()


@dataclass(frozen=True)
class StateField:
    """One semantic state component, tagged as event state or contract memory."""

    field_name: str
    kind: str = "contract_memory"
    description: str = ""
    source_observables: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObligationSpec:
    """One emitted settlement obligation from the semantic contract."""

    obligation_id: str
    settle_date_rule: str
    amount_expression: str
    currency: str = ""
    settlement_kind: str = "cash"
    trigger: str = ""
    provenance: str = ""


@dataclass(frozen=True)
class ControllerProtocol:
    """Tranche-1 controller protocol for strategic rights."""

    controller_style: str = "identity"
    controller_role: str = "none"
    decision_phase: str = "decision"
    schedule_role: str = ""
    admissible_actions: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class SemanticAuditInfo:
    """Minimal audit and provenance metadata for one semantic slice."""

    semantic_origin: str = ""
    provenance: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    legacy_mirrors: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImplementationHints:
    """Implementation-facing hints that do not change contract meaning."""

    preserve_route_behavior: bool = True
    event_machine_source: str = ""
    primary_schedule_role: str = ""
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticMarketInputSpec:
    """One named market input in a semantic contract."""

    input_id: str
    description: str = ""
    capability: str | None = None
    aliases: tuple[str, ...] = ()
    connector_hint: str = ""
    derivable_from: tuple[str, ...] = ()
    allowed_provenance: tuple[str, ...] = ("observed",)


@dataclass(frozen=True)
class SemanticUnderlyingAxes:
    """Canonical underlier axes carried independently from route identity."""

    asset_class: str = ""
    identifiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticDraftRule:
    """One ordered semantic-contract drafting rule."""

    name: str
    matcher: Callable[[str, str | None], bool]
    builder: Callable[[str, str, str | None, Any], SemanticContract]


@dataclass(frozen=True)
class SemanticDraftMatcherProfile:
    """Declarative matcher inputs for one semantic drafting family."""

    rule_name: str
    instrument_aliases: tuple[str, ...] = ()
    positive_cues: tuple[str, ...] = ()
    negative_cues: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticDraftVariantProfile:
    """Declarative variant resolution profile for one semantic drafting family."""

    variant_key: str
    instrument_aliases: tuple[str, ...] = ()
    selection_cues: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticMethodSurfaceDefinition:
    """One registered family/method surface for semantic-contract assembly."""

    method: str
    target_modules: tuple[str, ...] = ()
    primitive_families: tuple[str, ...] = ()
    adapter_obligations: tuple[str, ...] = ()
    spec_schema_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticFamilyDefinition:
    """One registry-backed semantic family definition."""

    family_key: str
    semantic_id: str
    candidate_methods: tuple[str, ...]
    default_preferred_method: str | None
    method_surfaces: Mapping[str, SemanticMethodSurfaceDefinition]


@dataclass(frozen=True)
class SemanticMethodCompositionGap:
    """Reusable capability evidence for one unsupported semantic method lane."""

    summary: str
    available_capabilities: tuple[str, ...] = ()
    missing_capabilities: tuple[str, ...] = ()


class UnsupportedSemanticMethodError(ValueError):
    """Raised when a semantic family lacks an admitted method composition."""

    def __init__(
        self,
        *,
        family_key: str,
        requested_method: str,
        supported_methods: tuple[str, ...],
        gap: SemanticMethodCompositionGap | None = None,
    ) -> None:
        self.family_key = family_key
        self.requested_method = requested_method
        self.supported_methods = tuple(supported_methods)
        self.gap = gap
        unsupported = (
            f"Semantic family `{family_key}` does not support method "
            f"`{requested_method}`."
        )
        summary = f"{unsupported} {gap.summary}" if gap is not None else unsupported
        super().__init__(summary)

    def to_blocker_details(self) -> dict[str, object]:
        """Return a task-persistable composition-gap packet."""
        available = tuple(self.gap.available_capabilities if self.gap else ())
        missing = tuple(self.gap.missing_capabilities if self.gap else ())
        summary = str(self)
        blocker_id = (
            "missing_composition_surface:"
            f"{self.family_key}:{self.requested_method}"
        )
        return {
            "reason": "semantic_method_composition_gap",
            "summary": summary,
            "semantic_family": self.family_key,
            "requested_method": self.requested_method,
            "supported_methods": list(self.supported_methods),
            "available_capabilities": sorted(available),
            "missing_capabilities": sorted(missing),
            "blocker_codes": [blocker_id],
            "blocker_report": {
                "summary": summary,
                "should_block": True,
                "blockers": [
                    {
                        "id": blocker_id,
                        "category": "missing_computational_abstraction",
                        "severity": "high",
                        "summary": summary,
                        "evidence": list(available),
                    }
                ],
            },
        }


_SEMANTIC_METHOD_COMPOSITION_GAPS = MappingProxyType(
    {
        (
            "physical_bermudan_swaption",
            "monte_carlo",
        ): SemanticMethodCompositionGap(
            summary=(
                "Physical Bermudan swaption Monte Carlo requires an admitted "
                "composition from convention-complete co-terminal swap tails "
                "into pathwise physical exercise valuation."
            ),
            available_capabilities=(
                "convention_complete_co_terminal_swap_tails",
                "dual_curve_projection",
                "named_hull_white_parameters",
                "physical_bermudan_swaption_lattice",
            ),
            missing_capabilities=(
                "physical_swap_tail_path_projection",
                "pathwise_numeraire_discounting",
                "swap_value_paths_to_early_exercise_control",
            ),
        ),
        (
            "rate_style_swaption:bermudan",
            "monte_carlo",
        ): SemanticMethodCompositionGap(
            summary=(
                "Bermudan swaption Monte Carlo requires an admitted composition "
                "from irregular exercise dates and pathwise swap values into an "
                "early-exercise control with pathwise numeraire discounting."
            ),
            available_capabilities=(
                "hull_white_factor_simulation",
                "irregular_exercise_schedule",
                "longstaff_schwartz_continuation",
                "pathwise_swap_value_projection",
            ),
            missing_capabilities=(
                "exercise_schedule_to_simulation_grid",
                "pathwise_numeraire_discounting",
                "swap_value_paths_to_early_exercise_control",
            ),
        ),
    }
)


def _to_compact_dict(obj) -> dict:
    """Return a dict with only non-default, non-empty fields from a frozen dataclass."""
    result: dict = {}
    for f in dataclasses.fields(obj):
        val = getattr(obj, f.name)
        if val is None:
            continue
        if isinstance(val, tuple) and len(val) == 0:
            continue
        if val == f.default:
            continue
        if f.default is not dataclasses.MISSING and val == f.default:
            continue
        if f.default_factory is not dataclasses.MISSING and val == f.default_factory():
            continue
        result[f.name] = val
    return result


@dataclass(frozen=True)
class SemanticProductSemantics:
    """Typed product semantics for one canonical semantic slice."""

    # --- Identity ---
    semantic_id: str
    semantic_version: str
    instrument_class: str
    instrument_aliases: tuple[str, ...]
    payoff_family: str
    derivative_family: str = ""
    underlying: SemanticUnderlyingAxes = field(default_factory=SemanticUnderlyingAxes)
    option_type: str = ""

    # --- Underlier & Payoff ---
    conventions: ConventionEnv = field(default_factory=ConventionEnv)
    timeline: SemanticTimeline = field(default_factory=SemanticTimeline)
    underlier_structure: str = ""
    payoff_rule: str = ""
    settlement_rule: str = ""
    payoff_traits: tuple[str, ...] = ()
    observables: tuple[ObservableSpec, ...] = ()
    state_fields: tuple[StateField, ...] = ()
    obligations: tuple[ObligationSpec, ...] = ()
    controller_protocol: ControllerProtocol = field(default_factory=ControllerProtocol)
    audit_info: SemanticAuditInfo = field(default_factory=SemanticAuditInfo)
    implementation_hints: ImplementationHints = field(default_factory=ImplementationHints)
    term_fields: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}))

    # --- Exercise & Path ---
    exercise_style: str = "none"
    path_dependence: str = "terminal_markov"
    schedule_dependence: bool = False
    state_dependence: str = "terminal_markov"
    model_family: str = "generic"
    multi_asset: bool = False

    # --- Schedule & Observation ---
    observation_schedule: tuple[str, ...] = ()
    observation_basis: str = ""
    selection_operator: str = ""
    selection_scope: str = ""
    selection_count: int = 0
    lock_rule: str = ""
    aggregation_rule: str = ""
    maturity_settlement_rule: str = ""

    # --- Composition ---
    constituents: tuple[str, ...] = ()
    state_variables: tuple[str, ...] = ()
    event_transitions: tuple[str, ...] = ()
    event_machine: object | None = None  # EventMachine when typed

    def to_compact_dict(self) -> dict:
        """Return a dict with only non-default, non-empty fields."""
        return _to_compact_dict(self)


@dataclass(frozen=True)
class SemanticMarketDataContract:
    """Market-data requirements and provenance policy."""

    required_inputs: tuple[SemanticMarketInputSpec, ...]
    optional_inputs: tuple[SemanticMarketInputSpec, ...] = ()
    derivable_inputs: tuple[str, ...] = ()
    estimation_policy: tuple[str, ...] = ()
    provenance_requirements: tuple[str, ...] = ()
    missing_data_error_policy: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticMethodContract:
    """Candidate and supported method families for a semantic slice."""

    candidate_methods: tuple[str, ...]
    reference_methods: tuple[str, ...] = ()
    production_methods: tuple[str, ...] = ()
    unsupported_variants: tuple[str, ...] = ()
    method_limitations: tuple[str, ...] = ()
    preferred_method: str | None = None


@dataclass(frozen=True)
class SemanticValidationContract:
    """Validation and cross-check expectations for a semantic slice."""

    bundle_hints: tuple[str, ...] = ()
    universal_checks: tuple[str, ...] = ()
    semantic_checks: tuple[str, ...] = ()
    comparison_targets: tuple[str, ...] = ()
    reduction_cases: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticBlueprintHints:
    """Compiler hints for later route and module selection."""

    target_modules: tuple[str, ...] = ()
    primitive_families: tuple[str, ...] = ()
    adapter_obligations: tuple[str, ...] = ()
    proving_tasks: tuple[str, ...] = ()
    blocked_by: tuple[str, ...] = ()
    spec_schema_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticContract:
    """Top-level typed semantic contract."""

    product: SemanticProductSemantics
    market_data: SemanticMarketDataContract
    methods: SemanticMethodContract
    validation: SemanticValidationContract
    blueprint: SemanticBlueprintHints
    description: str = ""
    calibration: object | None = None  # CalibrationContract when typed

    @property
    def semantic_id(self) -> str:
        """Return the normalized semantic identifier."""
        return self.product.semantic_id


_SEMANTIC_FAMILY_REGISTRY = _build_semantic_family_registry()


def parse_semantic_contract(spec: SemanticContract | dict[str, Any] | str) -> SemanticContract:
    """Parse a semantic contract from an object, dict, or YAML string."""
    if isinstance(spec, SemanticContract):
        return spec
    if isinstance(spec, str):
        payload = yaml.safe_load(spec) or {}
    else:
        payload = dict(spec)

    return SemanticContract(
        product=_parse_product_semantics(payload["product"]),
        market_data=_parse_market_data_contract(payload["market_data"]),
        methods=_parse_method_contract(payload["methods"]),
        validation=_parse_validation_contract(payload.get("validation", {})),
        blueprint=_parse_blueprint_hints(payload.get("blueprint", {})),
        description=str(payload.get("description", "")).strip(),
        calibration=payload.get("calibration"),
    )


def semantic_contract_summary(contract: SemanticContract | dict[str, Any] | str) -> dict[str, Any]:
    """Return a YAML-safe summary of a semantic contract for request metadata."""
    parsed = parse_semantic_contract(contract)
    concept = get_semantic_concept_definition(parsed.product.semantic_id)
    family_key = _semantic_family_key(
        parsed.product.semantic_id,
        exercise_style=parsed.product.exercise_style,
    )
    surface_summary: dict[str, object] | None = None
    try:
        surface = resolve_semantic_method_surface(
            parsed.product.semantic_id,
            parsed.methods.preferred_method or parsed.methods.candidate_methods[0],
            exercise_style=parsed.product.exercise_style,
        )
    except (IndexError, ValueError):
        surface = None
    if surface is not None:
        surface_summary = {
            "method": surface.method,
            "target_modules": list(surface.target_modules),
            "primitive_families": list(surface.primitive_families),
            "spec_schema_hints": list(surface.spec_schema_hints),
        }
    return {
        "semantic_id": parsed.product.semantic_id,
        "semantic_version": parsed.product.semantic_version,
        "semantic_concept": semantic_concept_summary(concept),
        "product": {
            "instrument_class": parsed.product.instrument_class,
            "derivative_family": parsed.product.derivative_family,
            "underlier_structure": parsed.product.underlier_structure,
            "underlying": _yaml_safe_value(parsed.product.underlying),
            "payoff_family": parsed.product.payoff_family,
            "option_type": parsed.product.option_type,
            "payoff_rule": parsed.product.payoff_rule,
            "settlement_rule": parsed.product.settlement_rule,
            "observation_schedule": list(parsed.product.observation_schedule),
            "constituents": list(parsed.product.constituents),
            "exercise_style": parsed.product.exercise_style,
            "path_dependence": parsed.product.path_dependence,
            "schedule_dependence": parsed.product.schedule_dependence,
            "state_dependence": parsed.product.state_dependence,
            "selection_scope": parsed.product.selection_scope,
            "selection_operator": parsed.product.selection_operator,
            "selection_count": parsed.product.selection_count,
            "lock_rule": parsed.product.lock_rule,
            "aggregation_rule": parsed.product.aggregation_rule,
            "multi_asset": parsed.product.multi_asset,
            "term_fields": _yaml_safe_value(parsed.product.term_fields),
        },
        "typed_semantics": {
            "phase_order": list(parsed.product.timeline.phase_order),
            "observables": [
                {
                    "observable_id": item.observable_id,
                    "observable_type": item.observable_type,
                    "availability_phase": item.availability_phase,
                    "schedule_role": item.schedule_role,
                }
                for item in parsed.product.observables
            ],
            "state_fields": [
                {
                    "field_name": item.field_name,
                    "kind": item.kind,
                    "tags": list(item.tags),
                }
                for item in parsed.product.state_fields
            ],
            "obligations": [
                {
                    "obligation_id": item.obligation_id,
                    "settle_date_rule": item.settle_date_rule,
                    "settlement_kind": item.settlement_kind,
                }
                for item in parsed.product.obligations
            ],
            "controller_protocol": {
                "controller_style": parsed.product.controller_protocol.controller_style,
                "controller_role": parsed.product.controller_protocol.controller_role,
                "decision_phase": parsed.product.controller_protocol.decision_phase,
                "schedule_role": parsed.product.controller_protocol.schedule_role,
            },
            "implementation_hints": {
                "preserve_route_behavior": parsed.product.implementation_hints.preserve_route_behavior,
                "event_machine_source": parsed.product.implementation_hints.event_machine_source,
                "primary_schedule_role": parsed.product.implementation_hints.primary_schedule_role,
            },
            "event_machine_present": parsed.product.event_machine is not None,
        },
        "market_data": {
            "required_inputs": [item.input_id for item in parsed.market_data.required_inputs],
            "optional_inputs": [item.input_id for item in parsed.market_data.optional_inputs],
        },
        "methods": {
            "family_key": family_key,
            "candidate_methods": list(parsed.methods.candidate_methods),
            "preferred_method": parsed.methods.preferred_method,
            "registered_surface": surface_summary,
        },
        "blueprint": {
            "target_modules": list(parsed.blueprint.target_modules),
            "primitive_families": list(parsed.blueprint.primitive_families),
        },
    }


def make_ranked_observation_basket_contract(
    *,
    description: str,
    constituents: tuple[str, ...] | list[str],
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "monte_carlo",
    include_correlation: bool = True,
) -> SemanticContract:
    """Construct the canonical ranked-observation basket semantic contract."""
    constituent_names = _tuple(constituents)
    schedule = _normalize_schedule(observation_schedule)
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "ranked_observation_basket",
        preferred_method=preferred_method,
    )
    if len(constituent_names) < 2:
        raise ValueError("Ranked observation basket contract requires at least two constituents.")
    if not schedule:
        raise ValueError("Ranked observation basket contract requires an observation schedule.")

    product = SemanticProductSemantics(
        semantic_id="ranked_observation_basket",
        semantic_version="c2.0",
        instrument_class="basket_path_payoff",
        instrument_aliases=("ranked_observation_basket", "ranked_selection_basket", "basket_path_payoff"),
        payoff_family="basket_path_payoff",
        timeline=_default_semantic_timeline(
            schedule,
            settlement_dates=schedule[-1:],
            state_update_dates=schedule,
        ),
        underlier_structure="multi_asset_basket",
        payoff_rule="ranked_observation_path_payoff",
        settlement_rule="settle_once_at_maturity",
        payoff_traits=(
            "ranked_observation",
            "remaining_selection",
            "remove_selected",
            "locked_returns",
            "maturity_settlement",
        ),
        observables=(
            ObservableSpec(
                observable_id="constituent_spots",
                observable_type="spot_vector",
                description="Observed constituent spots at each ranked observation date.",
                source="underlier_spots",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="ranked_constituent_return",
                observable_type="simple_return",
                description="Derived simple return used for ranked constituent selection.",
                source="derived_from_constituent_spots",
                schedule_role="determination_dates",
                availability_phase="determination",
                dependencies=("constituent_spots",),
            ),
        ),
        state_fields=(
            StateField(
                field_name="remaining_constituents",
                kind="contract_memory",
                description="Constituents that remain eligible for future observation dates.",
                source_observables=("ranked_constituent_return",),
                tags=("pathwise_only", "remaining_pool"),
            ),
            StateField(
                field_name="locked_returns",
                kind="contract_memory",
                description="Returns locked at prior ranked observations.",
                source_observables=("ranked_constituent_return",),
                tags=("pathwise_only", "locked_cashflow_state"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="maturity_cash_settlement",
                settle_date_rule="settle_once_at_maturity",
                amount_expression="average_locked_returns",
                settlement_kind="cash",
                trigger="all_observations_complete",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="identity",
            controller_role="none",
            decision_phase="decision",
            schedule_role="",
            admissible_actions=(),
            description="Automatic ranked-selection transitions only; no strategic controller.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        exercise_style="none",
        path_dependence="path_dependent",
        schedule_dependence=True,
        state_dependence="path_dependent",
        model_family="equity_multi_asset",
        multi_asset=True,
        observation_schedule=schedule,
        observation_basis="simple_return",
        selection_operator="best_of_remaining",
        selection_scope="remaining_constituents",
        selection_count=1,
        lock_rule="remove_selected",
        aggregation_rule="average_locked_returns",
        maturity_settlement_rule="settle_once_at_maturity",
        constituents=constituent_names,
        state_variables=("remaining_constituents", "locked_returns"),
        event_transitions=(
            "rank_remaining_constituents",
            "remove_selected_constituent",
            "lock_simple_return",
            "settle_at_maturity",
        ),
        event_machine=_derive_event_machine(
            (
                "rank_remaining_constituents",
                "remove_selected_constituent",
                "lock_simple_return",
                "settle_at_maturity",
            ),
            state_dependence="path_dependent",
        ),
    )

    required_inputs = [
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for maturity settlement.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_spots",
            description="Current spot levels for each basket constituent.",
            capability="spot",
            aliases=("spots", "basket_spots", "underlier_spot"),
            connector_hint="Provide one spot per constituent.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Implied volatility surface for each basket constituent.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide implied vols or a surface.",
            allowed_provenance=("observed",),
        ),
    ]
    if include_correlation:
        required_inputs.append(
        SemanticMarketInputSpec(
            input_id="correlation_matrix",
            description="Pairwise correlation matrix across basket constituents.",
            capability="model_parameters",
            aliases=("correlation", "corr", "basket_correlation"),
            connector_hint="Provide a positive-definite correlation matrix in model_parameters.",
            derivable_from=(),
            allowed_provenance=(
                "observed",
                "estimated",
                "calibrated",
                "implied",
                "sampled",
                "synthetic",
            ),
        )
    )

    market_data = SemanticMarketDataContract(
        required_inputs=tuple(required_inputs),
        optional_inputs=(),
        derivable_inputs=(),
        estimation_policy=(
            "never_fabricate_correlation_matrix",
            "derive_forward_curve_from_discount_curve_when_available",
        ),
        provenance_requirements=(
            "observed_or_estimated_correlation_required_for_multi_asset_mc",
        ),
        missing_data_error_policy=(
            "fail_fast_on_missing_discount_or_spot_or_vol_or_correlation",
        ),
    )

    methods = SemanticMethodContract(
        candidate_methods=definition.candidate_methods,
        reference_methods=(normalized_method,),
        production_methods=(normalized_method,),
        preferred_method=normalized_method,
    )

    validation = SemanticValidationContract(
        bundle_hints=("ranked_observation_basket_contract",),
        universal_checks=(
            "observation_schedule_present",
            "constituents_present",
            "selection_scope_remaining_constituents",
            "selection_count_is_one",
            "correlation_required_for_multi_asset_monte_carlo",
        ),
        semantic_checks=(
            "best_performer_selected_from_remaining_pool",
            "selected_constituent_removed_after_lock",
            "simple_return_locked_per_observation",
            "settle_once_at_maturity",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("three_constituent_three_date_basket",),
    )

    blueprint = SemanticBlueprintHints(
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_ranked_observation_contract",
            "emit_bounded_semantic_blueprint",
        ),
        blocked_by=(),
        spec_schema_hints=surface.spec_schema_hints,
    )

    return SemanticContract(
        product=product,
        market_data=market_data,
        methods=methods,
        validation=validation,
        blueprint=blueprint,
        description=description,
    )


def make_terminal_basket_option_contract(
    *,
    description: str,
    constituents: tuple[str, str] | list[str],
    expiry_date: str,
    notional: float,
    spots: tuple[float, float] | list[float],
    volatilities: tuple[float, float] | list[float],
    dividend_yields: tuple[float, float] | list[float],
    strike: float,
    correlation: tuple[tuple[float, float], tuple[float, float]] | list[list[float]],
    day_count: str,
    n_paths: int,
    n_steps: int,
    seed: int,
    mc_method: str,
    contract_profile: str,
    preferred_method: str = "analytical",
) -> SemanticContract:
    """Construct the bounded two-asset European terminal best-of contract."""
    constituent_names = _tuple(constituents)
    if len(constituent_names) != 2:
        raise ValueError("Terminal basket option contract requires exactly two constituents.")
    schedule = _normalize_schedule((expiry_date,))
    if len(schedule) != 1:
        raise ValueError("Terminal basket option contract requires one expiry date.")
    spot_values = tuple(float(value) for value in spots)
    vol_values = tuple(float(value) for value in volatilities)
    dividend_values = tuple(float(value) for value in dividend_yields)
    correlation_values = tuple(
        tuple(float(value) for value in row)
        for row in correlation
    )
    if not all(len(values) == 2 for values in (spot_values, vol_values, dividend_values)):
        raise ValueError("Terminal basket market vectors must align to two constituents.")
    if len(correlation_values) != 2 or any(len(row) != 2 for row in correlation_values):
        raise ValueError("Terminal basket correlation must be a 2x2 matrix.")
    n_paths_value = int(n_paths)
    n_steps_value = int(n_steps)
    if n_paths_value < 1:
        raise ValueError("n_paths must be at least 1")
    if n_steps_value < 1:
        raise ValueError("n_steps must be at least 1")
    mc_method_value = str(mc_method).strip().lower()
    if mc_method_value not in {"exact", "euler"}:
        raise ValueError("mc_method must be one of: exact, euler")

    definition, surface, normalized_method = _resolve_registered_family_surface(
        "terminal_basket_option",
        preferred_method=preferred_method,
    )
    product = SemanticProductSemantics(
        semantic_id="terminal_basket_option",
        semantic_version="c2.0",
        instrument_class="basket_option",
        instrument_aliases=("terminal_basket_option", "rainbow_option", "best_of_option"),
        payoff_family="basket_option",
        derivative_family="option",
        underlying=SemanticUnderlyingAxes(
            asset_class="equity",
            identifiers=constituent_names,
        ),
        option_type="call",
        conventions=ConventionEnv(
            day_count_convention=str(day_count),
            payment_currency="USD",
            reporting_currency="USD",
        ),
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule,
        ),
        underlier_structure="two_asset_terminal_basket",
        payoff_rule="best_of_call",
        settlement_rule="cash_settle_at_expiry",
        payoff_traits=(
            "two_asset_terminal_basket",
            "best_of",
            "terminal_only",
            "discounting",
            "vol_surface_dependence",
            "correlation_dependence",
        ),
        observables=(
            ObservableSpec(
                observable_id="terminal_constituent_spots",
                observable_type="spot_vector",
                description="Two constituent spots observed once at expiry.",
                source="underlier_spots",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="terminal_spot_vector",
                kind="event_state",
                description="Two-asset terminal state used by the best-of payoff.",
                source_observables=("terminal_constituent_spots",),
                tags=("terminal_markov",),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="expiry_cash_settlement",
                settle_date_rule="cash_settle_at_expiry",
                amount_expression="notional_times_best_of_call_payoff",
                currency="USD",
                settlement_kind="cash",
                trigger="positive_terminal_intrinsic",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=(
            ControllerProtocol(
                controller_style="identity",
                controller_role="none",
                decision_phase="decision",
                schedule_role="",
                admissible_actions=(),
                description="Automatic terminal payoff evaluation on the Monte Carlo lane.",
            )
            if normalized_method == "monte_carlo"
            else ControllerProtocol(
                controller_style="holder_max",
                controller_role="holder",
                decision_phase="decision",
                schedule_role="decision_dates",
                admissible_actions=("exercise", "continue"),
                description="European exercise decision only at expiry.",
            )
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        term_fields=MappingProxyType(
            {
                "contract_profile": str(contract_profile),
                "notional": float(notional),
                "spots": spot_values,
                "volatilities": vol_values,
                "dividend_yields": dividend_values,
                "strike": float(strike),
                "correlation": correlation_values,
                "day_count": str(day_count),
                "n_paths": n_paths_value,
                "n_steps": n_steps_value,
                "seed": int(seed),
                "mc_method": mc_method_value,
            }
        ),
        exercise_style="european",
        path_dependence="terminal_markov",
        schedule_dependence=False,
        state_dependence="terminal_markov",
        model_family="multi_asset_diffusion",
        multi_asset=True,
        observation_schedule=schedule,
        observation_basis="terminal_spot_vector",
        maturity_settlement_rule="cash_settle_at_expiry",
        constituents=constituent_names,
        state_variables=("terminal_spot_vector",),
        event_transitions=("observe_terminal_spots", "evaluate_best_of_call", "settle_at_expiry"),
        event_machine=_derive_event_machine(
            ("observe_terminal_spots", "evaluate_best_of_call", "settle_at_expiry"),
            state_dependence="terminal_markov",
        ),
    )
    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="USD discount curve for terminal settlement.",
            capability="discount_curve",
            aliases=("discount", "domestic_rate"),
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_spots",
            description="Ordered SPX and NDX spot vector.",
            capability="spot",
            aliases=("spots",),
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surfaces",
            description="Ordered constituent volatility inputs.",
            capability="black_vol_surface",
            aliases=("volatilities", "vols"),
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="dividend_yields",
            description="Ordered constituent continuous dividend yields.",
            capability="forward_curve",
            aliases=("carry", "dividend_rates"),
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="correlation_matrix",
            description="Explicit symmetric 2x2 terminal diffusion correlation.",
            capability="model_parameters",
            aliases=("correlation", "corr"),
            allowed_provenance=("observed",),
        ),
    )
    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        provenance_requirements=("named_market_scenario_required",),
        missing_data_error_policy=("fail_fast_on_missing_terminal_basket_input",),
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("terminal_basket_option_contract",),
        universal_checks=(
            "exactly_two_constituents",
            "one_terminal_observation",
            "european_exercise_only",
        ),
        semantic_checks=(
            "best_of_call_payoff",
            "shared_market_coordinates_across_methods",
            "notional_applied_once",
        ),
        comparison_targets=("analytical", "monte_carlo"),
        reduction_cases=("two_asset_european_terminal_best_of_call",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=("validate_t102_terminal_basket_contract",),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def _semantic_method_contract(
    candidate_methods: tuple[str, ...] | list[str],
    *,
    preferred_method: str | None = None,
) -> SemanticMethodContract:
    """Build a deterministic method contract with a stable default method."""
    candidates = _normalize_methods(candidate_methods)
    preferred = normalize_method(preferred_method) if preferred_method else (
        candidates[0] if candidates else None
    )
    reference_methods = (preferred,) if preferred else ()
    production_methods = (preferred,) if preferred else ()
    return SemanticMethodContract(
        candidate_methods=candidates,
        reference_methods=reference_methods,
        production_methods=production_methods,
        preferred_method=preferred,
    )


def _semantic_market_data_contract(
    required_inputs: tuple[SemanticMarketInputSpec, ...] | list[SemanticMarketInputSpec],
    *,
    optional_inputs: tuple[SemanticMarketInputSpec, ...] | list[SemanticMarketInputSpec] = (),
    derivable_inputs: tuple[str, ...] | list[str] = (),
    estimation_policy: tuple[str, ...] | list[str] = (),
    provenance_requirements: tuple[str, ...] | list[str] = (),
    missing_data_error_policy: tuple[str, ...] | list[str] = (),
) -> SemanticMarketDataContract:
    """Build a deterministic market-data contract."""
    return SemanticMarketDataContract(
        required_inputs=tuple(required_inputs),
        optional_inputs=tuple(optional_inputs),
        derivable_inputs=_tuple(derivable_inputs),
        estimation_policy=_tuple(estimation_policy),
        provenance_requirements=_tuple(provenance_requirements),
        missing_data_error_policy=_tuple(missing_data_error_policy),
    )


def _semantic_validation_contract(
    *,
    bundle_hints: tuple[str, ...] | list[str] = (),
    universal_checks: tuple[str, ...] | list[str] = (),
    semantic_checks: tuple[str, ...] | list[str] = (),
    comparison_targets: tuple[str, ...] | list[str] = (),
    reduction_cases: tuple[str, ...] | list[str] = (),
) -> SemanticValidationContract:
    """Build a deterministic validation contract."""
    return SemanticValidationContract(
        bundle_hints=_tuple(bundle_hints),
        universal_checks=_tuple(universal_checks),
        semantic_checks=_tuple(semantic_checks),
        comparison_targets=_tuple(comparison_targets),
        reduction_cases=_tuple(reduction_cases),
    )


def _semantic_blueprint_hints(
    *,
    target_modules: tuple[str, ...] | list[str] = (),
    primitive_families: tuple[str, ...] | list[str] = (),
    adapter_obligations: tuple[str, ...] | list[str] = (),
    proving_tasks: tuple[str, ...] | list[str] = (),
    blocked_by: tuple[str, ...] | list[str] = (),
    spec_schema_hints: tuple[str, ...] | list[str] = (),
) -> SemanticBlueprintHints:
    """Build deterministic compiler hints for a semantic contract."""
    return SemanticBlueprintHints(
        target_modules=_tuple(target_modules),
        primitive_families=_tuple(primitive_families),
        adapter_obligations=_tuple(adapter_obligations),
        proving_tasks=_tuple(proving_tasks),
        blocked_by=_tuple(blocked_by),
        spec_schema_hints=_tuple(spec_schema_hints),
    )


def _semantic_contract_from_sections(
    *,
    product: SemanticProductSemantics,
    required_inputs: tuple[SemanticMarketInputSpec, ...] | list[SemanticMarketInputSpec],
    optional_inputs: tuple[SemanticMarketInputSpec, ...] | list[SemanticMarketInputSpec] = (),
    derivable_inputs: tuple[str, ...] | list[str] = (),
    estimation_policy: tuple[str, ...] | list[str] = (),
    provenance_requirements: tuple[str, ...] | list[str] = (),
    missing_data_error_policy: tuple[str, ...] | list[str] = (),
    candidate_methods: tuple[str, ...] | list[str] = (),
    preferred_method: str | None = None,
    bundle_hints: tuple[str, ...] | list[str] = (),
    universal_checks: tuple[str, ...] | list[str] = (),
    semantic_checks: tuple[str, ...] | list[str] = (),
    comparison_targets: tuple[str, ...] | list[str] = (),
    reduction_cases: tuple[str, ...] | list[str] = (),
    target_modules: tuple[str, ...] | list[str] = (),
    primitive_families: tuple[str, ...] | list[str] = (),
    adapter_obligations: tuple[str, ...] | list[str] = (),
    proving_tasks: tuple[str, ...] | list[str] = (),
    blocked_by: tuple[str, ...] | list[str] = (),
    spec_schema_hints: tuple[str, ...] | list[str] = (),
    description: str = "",
    calibration: object | None = None,
) -> SemanticContract:
    """Assemble one typed semantic contract from section-level inputs."""
    return SemanticContract(
        product=product,
        market_data=_semantic_market_data_contract(
            required_inputs,
            optional_inputs=optional_inputs,
            derivable_inputs=derivable_inputs,
            estimation_policy=estimation_policy,
            provenance_requirements=provenance_requirements,
            missing_data_error_policy=missing_data_error_policy,
        ),
        methods=_semantic_method_contract(
            candidate_methods,
            preferred_method=preferred_method,
        ),
        validation=_semantic_validation_contract(
            bundle_hints=bundle_hints,
            universal_checks=universal_checks,
            semantic_checks=semantic_checks,
            comparison_targets=comparison_targets,
            reduction_cases=reduction_cases,
        ),
        blueprint=_semantic_blueprint_hints(
            target_modules=target_modules,
            primitive_families=primitive_families,
            adapter_obligations=adapter_obligations,
            proving_tasks=proving_tasks,
            blocked_by=blocked_by,
            spec_schema_hints=spec_schema_hints,
        ),
        description=description,
        calibration=calibration,
    )


def _split_supported_dates(
    text: str,
    term_sheet,
    *,
    parameter_keys: tuple[str, ...],
) -> tuple[str, ...]:
    """Extract ordered schedule dates from structured fields or free text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in parameter_keys:
        value = parameters.get(key)
        if value:
            if isinstance(value, str):
                return _parse_name_list(value)
            return _normalize_schedule(value)
    return _extract_observation_schedule(text, term_sheet)


def _extract_primary_underlier(text: str, term_sheet) -> tuple[str, ...]:
    """Extract the primary underlier for single-name option-style requests."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in (
        "underlier_id",
        "underlier",
        "underlier_name",
        "underlier_symbol",
        "asset",
        "spot_name",
    ):
        value = parameters.get(key)
        if value:
            if isinstance(value, str):
                names = _parse_name_list(value)
            else:
                names = _tuple(value)
            if names:
                return (names[0],)

    stopwords = {
        "CALL",
        "CALLABLE",
        "CDS",
        "CREDIT",
        "CURRENCY",
        "DEFAULT",
        "DISCOUNT",
        "ENTITY",
        "EUR",
        "EURO",
        "FX",
        "FOR",
        "FROM",
        "IN",
        "ISSUER",
        "MATURITY",
        "OPTION",
        "PAYOFF",
        "PUT",
        "RATE",
        "REFERENCE",
        "SWAP",
        "SWAPTION",
        "THE",
        "UNDERLIER",
        "USD",
        "WITH",
    }
    tokens = re.findall(r"\b[A-Z][A-Z0-9_.-]{1,}\b", text)
    for token in tokens:
        upper = token.upper()
        if upper in stopwords:
            continue
        return (upper,)
    return ()


_CURRENCY_CODES = frozenset(
    {
        "AUD",
        "BRL",
        "CAD",
        "CHF",
        "CNY",
        "EUR",
        "GBP",
        "HKD",
        "JPY",
        "MXN",
        "NOK",
        "NZD",
        "SEK",
        "SGD",
        "USD",
        "ZAR",
    }
)


def _normalize_axis_token(value: object) -> str:
    """Normalize one semantic-axis token without inventing aliases."""
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def _infer_option_type(text: str, explicit: str | None = None) -> str:
    """Infer the canonical call/put side when a vanilla option request states it."""
    normalized_explicit = _normalize_axis_token(explicit)
    if normalized_explicit:
        return normalized_explicit
    lower = f" {str(text or '').lower()} "
    if re.search(r"\bput\b", lower):
        return "put"
    if re.search(r"\bcall\b", lower):
        return "call"
    return normalized_explicit


def _looks_like_currency_pair(value: str) -> bool:
    """Return whether a compact identifier looks like a currency pair."""
    token = str(value or "").strip().upper().replace("/", "").replace("-", "")
    return (
        len(token) == 6
        and token[:3] in _CURRENCY_CODES
        and token[3:] in _CURRENCY_CODES
    )


def _infer_underlying_asset_class(
    text: str,
    *,
    underliers: tuple[str, ...] | list[str] = (),
    explicit: str | None = None,
    default: str = "",
) -> str:
    """Infer the canonical underlier asset-class axis from explicit hints or request text."""
    normalized_explicit = _normalize_axis_token(explicit)
    if normalized_explicit:
        return normalized_explicit
    normalized_default = _normalize_axis_token(default)
    lower = f" {str(text or '').lower()} "
    if " fx " in lower or "foreign exchange" in lower or "currency pair" in lower:
        return "fx"
    if any(_looks_like_currency_pair(item) for item in _tuple(underliers)):
        return "fx"
    if " rate " in lower or " swaption " in lower or " caplet " in lower or " floorlet " in lower:
        return "rate"
    if " future " in lower or " futures " in lower:
        return "future"
    if " credit " in lower or " cds " in lower:
        return "credit"
    if " commodity " in lower:
        return "commodity"
    if " equity " in lower or " stock " in lower or " share " in lower:
        return "equity"
    return normalized_default


def _extract_rate_cap_floor_schedule(
    text: str,
    term_sheet,
    *,
    instrument_class: str,
) -> tuple[str, ...]:
    """Extract a cap/floor strip schedule, falling back to a structural placeholder."""
    schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=(
            "observation_schedule",
            "observation_dates",
            "payment_schedule",
            "payment_dates",
            "fixing_schedule",
            "fixing_dates",
            "start_date",
            "end_date",
            "maturity_date",
            "expiry_date",
        ),
    )
    if schedule:
        return schedule

    tenor_match = re.search(r"\b(\d+)\s*([ym])\b", text, flags=re.IGNORECASE)
    if tenor_match is not None:
        tenor_value = tenor_match.group(1)
        tenor_unit = tenor_match.group(2).upper()
        return (f"{instrument_class}_tenor_{tenor_value}{tenor_unit}",)
    return (f"{instrument_class}_schedule_placeholder",)


def make_vanilla_option_contract(
    *,
    description: str,
    underliers: tuple[str, ...] | list[str],
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "analytical",
    underlying_asset_class: str | None = None,
    option_type: str | None = None,
) -> SemanticContract:
    """Construct a generic vanilla option semantic contract."""
    underlier_names = _tuple(underliers)
    schedule = _normalize_schedule(observation_schedule)
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "vanilla_option",
        preferred_method=preferred_method,
    )
    if not underlier_names:
        raise ValueError("Vanilla option contract requires at least one underlier.")
    if not schedule:
        raise ValueError("Vanilla option contract requires an expiry or exercise schedule.")
    resolved_underlying_asset_class = _infer_underlying_asset_class(
        description,
        underliers=underlier_names,
        explicit=underlying_asset_class,
        default="equity",
    )
    resolved_option_type = _infer_option_type(description, option_type)

    product = SemanticProductSemantics(
        semantic_id="vanilla_option",
        semantic_version="c2.1",
        instrument_class="european_option",
        instrument_aliases=("vanilla_option", "european_option", "option"),
        payoff_family="vanilla_option",
        derivative_family="option",
        underlying=SemanticUnderlyingAxes(
            asset_class=resolved_underlying_asset_class,
            identifiers=underlier_names,
        ),
        option_type=resolved_option_type,
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule,
        ),
        underlier_structure="single_underlier",
        payoff_rule="vanilla_option_payoff",
        settlement_rule="cash_settle_at_expiry",
        payoff_traits=("discounting", "vol_surface_dependence"),
        observables=(
            ObservableSpec(
                observable_id="terminal_underlier_spot",
                observable_type="spot",
                description="Observed underlier spot at option expiry.",
                source="underlier_spot",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="underlier_price",
                kind="event_state",
                description="Observed terminal underlier price used for payoff determination.",
                source_observables=("terminal_underlier_spot",),
                tags=("terminal_markov", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="expiry_cash_settlement",
                settle_date_rule="cash_settle_at_expiry",
                amount_expression="vanilla_option_payoff",
                settlement_kind="cash",
                trigger="exercise_if_optimal_at_expiry",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="holder_max",
            controller_role="holder",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("exercise", "continue"),
            description="Holder exercise decision at expiry.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="decision_dates",
        ),
        exercise_style="european",
        path_dependence="terminal_markov",
        schedule_dependence=False,
        state_dependence="terminal_markov",
        model_family="equity_diffusion",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="terminal_payoff",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="",
        maturity_settlement_rule="cash_settle_at_expiry",
        constituents=underlier_names,
        state_variables=("underlier_price",),
        event_transitions=("evaluate_terminal_payoff", "settle_at_expiry"),
        event_machine=_derive_event_machine(
            ("evaluate_terminal_payoff", "settle_at_expiry"),
            state_dependence="terminal_markov",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for present-value discounting.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_spot",
            description="Spot level for the single underlier.",
            capability="spot",
            aliases=("spot", "underlier_spots", "underlier_price"),
            connector_hint="Provide the current spot for the priced underlier.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Implied volatility surface for the underlier.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide implied vol or a surface.",
            allowed_provenance=("observed",),
        ),
    )
    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("vanilla_option_contract",),
        universal_checks=(
            "single_underlier_present",
            "expiry_or_exercise_date_present",
            "settlement_rule_present",
        ),
        semantic_checks=(
            "terminal_payoff_evaluated_from_single_underlier",
            "settlement_occurs_at_expiry",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_underlier_terminal_payoff",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_vanilla_option_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def make_lookback_option_contract(
    *,
    description: str,
    underliers: tuple[str, ...] | list[str],
    observation_schedule: tuple[str, ...] | list[str],
    running_extreme: float,
    preferred_method: str = "analytical",
    underlying_asset_class: str | None = None,
    option_type: str | None = None,
) -> SemanticContract:
    """Construct the bounded fixed-strike continuous-lookback contract."""
    underlier_names = _tuple(underliers)
    schedule = _normalize_schedule(observation_schedule)
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "lookback_option",
        preferred_method=preferred_method,
    )
    if len(underlier_names) != 1:
        raise ValueError("Lookback option contract requires exactly one underlier.")
    if len(schedule) != 1:
        raise ValueError("Lookback option contract requires exactly one expiry date.")
    try:
        date.fromisoformat(schedule[0])
    except ValueError as exc:
        raise ValueError(
            "Lookback option contract requires a valid ISO expiry date."
        ) from exc
    resolved_running_extreme = float(running_extreme)
    if not math.isfinite(resolved_running_extreme) or resolved_running_extreme <= 0.0:
        raise ValueError("Lookback option running_extreme must be finite and positive.")
    resolved_underlying_asset_class = _infer_underlying_asset_class(
        description,
        underliers=underlier_names,
        explicit=underlying_asset_class,
        default="equity",
    )
    resolved_option_type = _infer_option_type(description, option_type)

    product = SemanticProductSemantics(
        semantic_id="lookback_option",
        semantic_version="c1.0",
        instrument_class="lookback_option",
        instrument_aliases=(
            "lookback_option",
            "fixed_strike_lookback",
            "continuous_lookback",
        ),
        payoff_family="lookback_option",
        derivative_family="option",
        underlying=SemanticUnderlyingAxes(
            asset_class=resolved_underlying_asset_class,
            identifiers=underlier_names,
        ),
        option_type=resolved_option_type,
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule,
        ),
        underlier_structure="single_underlier",
        payoff_rule="fixed_strike_lookback_payoff",
        settlement_rule="cash_settle_at_expiry",
        payoff_traits=(
            "lookback",
            "fixed_strike",
            "continuous_monitoring",
            "discounting",
            "vol_surface_dependence",
        ),
        observables=(
            ObservableSpec(
                observable_id="underlier_spot_path",
                observable_type="spot",
                description=(
                    "Continuously monitored underlier spot used to update the "
                    "running maximum or minimum."
                ),
                source="underlier_spot",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="underlier_price",
                kind="event_state",
                description="Current underlier price along the pricing path.",
                source_observables=("underlier_spot_path",),
                tags=(),
            ),
            StateField(
                field_name="running_extreme",
                kind="contract_memory",
                description="Running maximum for a call or minimum for a put.",
                source_observables=("underlier_spot_path",),
                tags=("pathwise_only",),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="expiry_cash_settlement",
                settle_date_rule="cash_settle_at_expiry",
                amount_expression="fixed_strike_lookback_payoff",
                settlement_kind="cash",
                trigger="exercise_if_positive_at_expiry",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="holder_max",
            controller_role="holder",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("exercise", "expire_worthless"),
            description="European exercise decision at expiry.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        term_fields=_freeze_mapping(
            {
                "lookback_type": "fixed_strike",
                "monitoring_style": "continuous",
                "running_extreme": resolved_running_extreme,
            }
        ),
        exercise_style="european",
        path_dependence="path_dependent",
        schedule_dependence=False,
        state_dependence="path_dependent",
        model_family="equity_diffusion",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="continuous_running_extremum",
        maturity_settlement_rule="cash_settle_at_expiry",
        constituents=underlier_names,
        state_variables=("underlier_price", "running_extreme"),
        event_transitions=(
            "observe_underlier_spot",
            "update_running_extreme",
            "evaluate_fixed_strike_lookback_payoff",
            "settle_at_expiry",
        ),
        event_machine=_derive_event_machine(
            (
                "observe_underlier_spot",
                "update_running_extreme",
                "evaluate_fixed_strike_lookback_payoff",
                "settle_at_expiry",
            ),
            state_dependence="path_dependent",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for expiry settlement.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_spot",
            description="Current spot level for the single underlier.",
            capability="spot",
            aliases=("spot", "underlier_spots", "underlier_price"),
            connector_hint="Provide the current spot for the priced underlier.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Black volatility surface for the underlier.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide constant scalar Black volatility at expiry and strike.",
            allowed_provenance=("observed",),
        ),
    )
    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("lookback_option_contract",),
        universal_checks=(
            "single_underlier_present",
            "expiry_date_present",
            "running_extreme_positive",
        ),
        semantic_checks=(
            "fixed_strike_semantics_preserved",
            "continuous_running_extremum_preserved",
            "settlement_occurs_at_expiry",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("fixed_strike_continuous_lookback",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "validate_lookback_option_contract",
            "compile_supported_lookback_method_surface",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def make_american_option_contract(
    *,
    description: str,
    underliers: tuple[str, ...] | list[str],
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "rate_tree",
    exercise_style: str = "american",
    underlying_asset_class: str | None = None,
    option_type: str | None = None,
) -> SemanticContract:
    """Construct a bounded early-exercise single-underlier option contract."""
    underlier_names = _tuple(underliers)
    schedule = _normalize_schedule(observation_schedule)
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "american_option",
        preferred_method=preferred_method,
    )
    if not underlier_names:
        raise ValueError("American option contract requires at least one underlier.")
    if not schedule:
        raise ValueError("American option contract requires an expiry or exercise schedule.")

    normalized_exercise = str(exercise_style).strip().lower()
    if normalized_exercise not in {"american", "bermudan"}:
        raise ValueError("American option contract only supports american or bermudan exercise.")
    resolved_underlying_asset_class = _infer_underlying_asset_class(
        description,
        underliers=underlier_names,
        explicit=underlying_asset_class,
        default="equity",
    )
    resolved_option_type = _infer_option_type(description, option_type)

    product = SemanticProductSemantics(
        semantic_id="american_option",
        semantic_version="c2.1",
        instrument_class="american_option",
        instrument_aliases=("american_option", "bermudan_option", "option"),
        payoff_family="vanilla_option",
        derivative_family="option",
        underlying=SemanticUnderlyingAxes(
            asset_class=resolved_underlying_asset_class,
            identifiers=underlier_names,
        ),
        option_type=resolved_option_type,
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule[-1:],
        ),
        underlier_structure="single_underlier",
        payoff_rule="vanilla_option_payoff",
        settlement_rule="cash_settle_at_expiry",
        payoff_traits=("discounting", "vol_surface_dependence", "early_exercise"),
        observables=(
            ObservableSpec(
                observable_id="underlier_spot",
                observable_type="spot",
                description="Observed underlier spot on candidate exercise dates.",
                source="underlier_spot",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="underlier_price",
                kind="event_state",
                description="Observed underlier price used for early-exercise payoff decisions.",
                source_observables=("underlier_spot",),
                tags=("terminal_markov", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="exercise_cash_settlement",
                settle_date_rule="cash_settle_at_expiry",
                amount_expression="vanilla_option_payoff",
                settlement_kind="cash",
                trigger="exercise_if_optimal_on_schedule",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="holder_max",
            controller_role="holder",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("exercise", "continue"),
            description="Holder exercise decision on each permitted exercise date.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="decision_dates",
        ),
        exercise_style=normalized_exercise,
        path_dependence="terminal_markov",
        schedule_dependence=(normalized_exercise == "bermudan"),
        state_dependence="terminal_markov",
        model_family="equity_diffusion",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="exercise_schedule",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="",
        maturity_settlement_rule="cash_settle_at_expiry",
        constituents=underlier_names,
        state_variables=("underlier_price",),
        event_transitions=("evaluate_early_exercise", "evaluate_terminal_payoff", "settle_at_expiry"),
        event_machine=_derive_event_machine(
            ("evaluate_early_exercise", "evaluate_terminal_payoff", "settle_at_expiry"),
            state_dependence="terminal_markov",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for present-value discounting.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_spot",
            description="Spot level for the single underlier.",
            capability="spot",
            aliases=("spot", "underlier_spots", "underlier_price"),
            connector_hint="Provide the current spot for the priced underlier.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Implied volatility surface for the underlier.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide implied vol or a surface.",
            allowed_provenance=("observed",),
        ),
    )
    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("american_option_contract",),
        universal_checks=(
            "single_underlier_present",
            "expiry_or_exercise_date_present",
            "settlement_rule_present",
        ),
        semantic_checks=(
            "holder_exercise_occurs_on_schedule",
            "settlement_occurs_at_expiry",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_underlier_early_exercise",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_american_option_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def make_quanto_option_contract(
    *,
    description: str,
    underliers: tuple[str, ...] | list[str],
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "analytical",
    underlying_asset_class: str | None = None,
    option_type: str | None = None,
    underlier_currency: str | None = None,
    domestic_currency: str | None = None,
    fx_pair: str | None = None,
    underlier_vol_surface_key: str | None = None,
    fx_vol_surface_key: str | None = None,
    quanto_correlation_key: str | None = None,
) -> SemanticContract:
    """Construct a generic quanto-style semantic contract."""
    underlier_names = _tuple(underliers)
    schedule = _normalize_schedule(observation_schedule)
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "quanto_option",
        preferred_method=preferred_method,
    )
    if not underlier_names:
        raise ValueError("Quanto option contract requires at least one underlier.")
    if not schedule:
        raise ValueError("Quanto option contract requires an expiry or exercise schedule.")
    resolved_underlying_asset_class = _infer_underlying_asset_class(
        description,
        underliers=underlier_names,
        explicit=underlying_asset_class,
        default="equity",
    )
    resolved_option_type = _infer_option_type(description, option_type)

    product = SemanticProductSemantics(
        semantic_id="quanto_option",
        semantic_version="c2.1",
        instrument_class="quanto_option",
        instrument_aliases=("quanto_option", "quanto", "fx_option"),
        payoff_family="vanilla_option",
        derivative_family="option",
        underlying=SemanticUnderlyingAxes(
            asset_class=resolved_underlying_asset_class,
            identifiers=underlier_names,
        ),
        option_type=resolved_option_type,
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule,
        ),
        underlier_structure="cross_currency_single_underlier",
        payoff_rule="quanto_adjusted_vanilla_payoff",
        settlement_rule="cash_settle_at_expiry_after_fx_conversion",
        payoff_traits=("discounting", "vol_surface_dependence", "fx_translation"),
        term_fields=_freeze_mapping(
            {
                key: value
                for key, value in {
                    "underlier_id": underlier_names[0],
                    "underlier_currency": underlier_currency,
                    "domestic_currency": domestic_currency,
                    "fx_pair": fx_pair,
                    "underlier_vol_surface_key": underlier_vol_surface_key,
                    "fx_vol_surface_key": fx_vol_surface_key,
                    "quanto_correlation_key": quanto_correlation_key,
                }.items()
                if value not in {None, ""}
            }
        ),
        observables=(
            ObservableSpec(
                observable_id="terminal_underlier_spot",
                observable_type="spot",
                description="Observed underlier spot at expiry.",
                source="underlier_spot",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="expiry_fx_rate",
                observable_type="fx_rate",
                description="Observed FX rate used for payout conversion at expiry.",
                source="fx_rates",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="underlier_price",
                kind="event_state",
                description="Observed terminal underlier price.",
                source_observables=("terminal_underlier_spot",),
                tags=("terminal_markov", "recombining_safe"),
            ),
            StateField(
                field_name="fx_rate",
                kind="event_state",
                description="Observed FX rate applied at settlement conversion.",
                source_observables=("expiry_fx_rate",),
                tags=("terminal_markov", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="expiry_quanto_cash_settlement",
                settle_date_rule="cash_settle_at_expiry_after_fx_conversion",
                amount_expression="quanto_adjusted_vanilla_payoff",
                settlement_kind="cash",
                trigger="exercise_if_optimal_at_expiry",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="holder_max",
            controller_role="holder",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("exercise", "continue"),
            description="Holder exercise decision at expiry after FX translation is known.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="decision_dates",
        ),
        exercise_style="european",
        path_dependence="terminal_markov",
        schedule_dependence=False,
        state_dependence="terminal_markov",
        model_family="fx_cross_currency",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="terminal_payoff",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="",
        maturity_settlement_rule="cash_settle_at_expiry_after_fx_conversion",
        constituents=underlier_names,
        state_variables=("underlier_price", "fx_rate"),
        event_transitions=("translate_payoff_through_fx", "settle_at_expiry"),
        event_machine=_derive_event_machine(
            ("translate_payoff_through_fx", "settle_at_expiry"),
            state_dependence="terminal_markov",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Domestic discount curve for present-value discounting.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the payout-currency discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="forward_curve",
            description="Forward curve for the underlier or funding leg.",
            capability="forward_curve",
            aliases=("forecast_curve", "forward_rate_curve"),
            connector_hint="Provide the relevant forward curve.",
            derivable_from=("discount_curve",),
            allowed_provenance=("observed", "derived"),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_spot",
            description="Spot level for the underlier asset.",
            capability="spot",
            aliases=("spot", "underlier_spots", "underlier_price"),
            connector_hint="Provide the current spot for the underlier.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="underlier_vol_surface",
            description="Implied volatility surface for the underlier.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface", "underlier_vol_surface_key"),
            connector_hint="Provide the exact named underlier surface when declared.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="fx_vol_surface",
            description="Implied volatility surface for the FX conversion factor.",
            capability="black_vol_surface",
            aliases=("fx_vol", "fx_volatility", "fx_vol_surface_key"),
            connector_hint="Provide the exact named FX surface when declared.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="fx_rates",
            description="FX spot rates needed for payout conversion.",
            capability="fx_rates",
            aliases=("fx", "fx_pair"),
            connector_hint="Provide the domestic/foreign FX rate.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="model_parameters",
            description="Correlation or model parameters for the cross-currency route.",
            capability="model_parameters",
            aliases=("quanto_correlation", "correlation_matrix"),
            connector_hint="Provide correlation / model parameters for the joint route.",
            allowed_provenance=(
                "observed",
                "estimated",
                "calibrated",
                "implied",
                "sampled",
                "synthetic",
            ),
        ),
    )
    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("quanto_option_contract",),
        universal_checks=(
            "single_underlier_present",
            "expiry_or_exercise_date_present",
            "fx_translation_present",
            "settlement_rule_present",
        ),
        semantic_checks=(
            "quanto_adjustment_applied",
            "fx_conversion_applied_before_settlement",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_underlier_cross_currency_payoff",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_quanto_option_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def make_callable_bond_contract(
    *,
    description: str,
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "rate_tree",
    term_fields: Mapping[str, object] | None = None,
) -> SemanticContract:
    """Construct a generic callable-bond semantic contract."""
    schedule = _normalize_schedule(observation_schedule)
    if not schedule:
        raise ValueError("Callable bond contract requires a call schedule.")
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "callable_bond",
        preferred_method=preferred_method,
    )

    product = SemanticProductSemantics(
        semantic_id="callable_bond",
        semantic_version="c2.1",
        instrument_class="callable_bond",
        instrument_aliases=("callable_bond", "callable_debt", "issuer_call_bond"),
        payoff_family="callable_fixed_income",
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="single_issuer_bond",
        payoff_rule="issuer_call_contingent_cashflow",
        settlement_rule="settle_on_call_or_maturity",
        payoff_traits=("callable", "fixed_coupons", "mean_reversion"),
        observables=(
            ObservableSpec(
                observable_id="rate_tree_state",
                observable_type="discount_curve",
                description="Rate-state observation driving callable bond continuation values.",
                source="discount_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="coupon_cashflow_schedule",
                observable_type="cashflow_schedule",
                description="Coupon dates and fixed cashflow amounts available on the bond schedule.",
                source="contract_terms",
                schedule_role="determination_dates",
                availability_phase="determination",
            ),
        ),
        state_fields=(
            StateField(
                field_name="call_schedule",
                kind="contract_memory",
                description="Issuer call schedule used for backward induction.",
                source_observables=(),
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="coupon_schedule",
                kind="contract_memory",
                description="Coupon schedule carried into exercise and settlement evaluation.",
                source_observables=("coupon_cashflow_schedule",),
                tags=("schedule_state", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="call_or_maturity_settlement",
                settle_date_rule="settle_on_call_or_maturity",
                amount_expression="issuer_call_contingent_cashflow",
                settlement_kind="cash",
                trigger="issuer_call_or_bond_maturity",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="issuer_min",
            controller_role="issuer",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("call", "continue"),
            description="Issuer call decision on scheduled call dates.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="decision_dates",
        ),
        term_fields=_freeze_mapping(term_fields),
        exercise_style="issuer_call",
        path_dependence="schedule_dependent",
        schedule_dependence=True,
        state_dependence="schedule_dependent",
        model_family="interest_rate",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="call_schedule",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="",
        maturity_settlement_rule="settle_on_call_or_maturity",
        constituents=(),
        state_variables=("call_schedule", "coupon_schedule"),
        event_transitions=("evaluate_call_decision", "backward_induction", "settle_on_call_or_maturity"),
        event_machine=_derive_event_machine(
            ("evaluate_call_decision", "backward_induction", "settle_on_call_or_maturity"),
            state_dependence="schedule_dependent",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for bond cashflows.",
            capability="discount_curve",
            aliases=("discount", "yield_curve"),
            connector_hint="Use the issuer discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Volatility / calibration surface for the rate tree.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide a calibration surface for the tree.",
            allowed_provenance=("observed",),
        ),
    )
    # Attach Hull-White calibration contract if available
    _calibration = None
    try:
        from trellis.agent.calibration_contract import hull_white_calibration_contract
        _calibration = hull_white_calibration_contract(fitting="swaption")
    except Exception:
        pass

    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("callable_bond_contract",),
        universal_checks=(
            "call_schedule_present",
            "settlement_rule_present",
            "issuer_call_logic_present",
        ),
        semantic_checks=(
            "issuer_call_decision_compares_continuation_value",
            "call_decision_applied_on_schedule",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_issuer_call_schedule",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_callable_bond_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
        calibration=_calibration,
    )


def make_range_accrual_contract(
    *,
    description: str,
    reference_index: str,
    observation_schedule: tuple[str, ...] | list[str],
    coupon_definition: Mapping[str, object] | None = None,
    range_condition: Mapping[str, object] | None = None,
    settlement_profile: Mapping[str, object] | None = None,
    callability: Mapping[str, object] | None = None,
    dynamic_features: Mapping[str, object] | None = None,
    preferred_method: str = "analytical",
) -> SemanticContract:
    """Construct the first checked semantic trade-entry contract for range accruals."""
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "range_accrual",
        preferred_method=preferred_method,
    )
    normalized_index = str(reference_index or "").strip().upper()
    schedule = _normalize_schedule(observation_schedule)
    normalized_coupon = _normalize_coupon_definition(coupon_definition)
    normalized_range = _normalize_range_condition(range_condition)
    normalized_settlement = _normalize_settlement_profile(settlement_profile)
    normalized_callability = _normalize_callability(callability)
    normalized_dynamic_features = _normalize_range_accrual_dynamic_features(
        dynamic_features
    )

    if not normalized_index:
        raise ValueError("Range accrual contract requires a reference index.")
    if not schedule:
        raise ValueError("Range accrual contract requires an observation schedule.")

    product = SemanticProductSemantics(
        semantic_id="range_accrual",
        semantic_version="c2.1",
        instrument_class="range_accrual",
        instrument_aliases=("range_accrual", "range_accrual_note", "range_note"),
        payoff_family="range_accrual_coupon",
        timeline=_default_semantic_timeline(
            schedule,
            settlement_dates=schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="single_curve_rate_style",
        payoff_rule="range_accrual_coupon_payment",
        settlement_rule="coupon_period_cash_settlement",
        payoff_traits=("coupon_accrual", "fixing_dependent", "range_condition"),
        observables=(
            ObservableSpec(
                observable_id="reference_rate_fixing",
                observable_type="forward_rate",
                description="Reference-index fixing observed on each accrual observation date.",
                source="forward_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="historical_fixing_history",
                observable_type="fixing_history",
                description="Historical fixings used when part of the schedule is already observed.",
                source="fixing_history",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="coupon_payment_schedule",
                observable_type="cashflow_schedule",
                description="Coupon payment schedule aligned with the accrual observation schedule.",
                source="contract_terms",
                schedule_role="determination_dates",
                availability_phase="determination",
            ),
        ),
        state_fields=(
            StateField(
                field_name="coupon_definition",
                kind="contract_memory",
                description="Coupon definition applied when the observed fixing remains in range.",
                source_observables=(),
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="range_condition",
                kind="contract_memory",
                description="Accrual range bounds and inclusion flags shared across coupon periods.",
                source_observables=(),
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="observed_reference_rate",
                kind="event_state",
                description="Observed reference-index fixing for the current accrual period.",
                source_observables=("reference_rate_fixing",),
                tags=("schedule_state", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="coupon_period_cashflow",
                settle_date_rule="coupon_period_cash_settlement",
                amount_expression="coupon_rate_if_fixing_in_range",
                settlement_kind="cash",
                trigger="fixing_in_range",
                provenance="semantic_contract",
            ),
            ObligationSpec(
                obligation_id="principal_repayment",
                settle_date_rule="principal_at_maturity",
                amount_expression="principal_redemption",
                settlement_kind="cash",
                trigger="maturity",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="identity",
            controller_role="none",
            decision_phase="decision",
            schedule_role="",
            admissible_actions=(),
            description="Range-accrual coupons accrue automatically from observed fixings.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        term_fields=_freeze_mapping(
            {
                "reference_index": normalized_index,
                "coupon_definition": dict(normalized_coupon),
                "range_condition": dict(normalized_range),
                "settlement_profile": dict(normalized_settlement),
                "callability": dict(normalized_callability),
                "dynamic_features": dict(normalized_dynamic_features),
            }
        ),
        exercise_style="issuer_call" if normalized_callability else "none",
        path_dependence="schedule_dependent",
        schedule_dependence=True,
        state_dependence="schedule_dependent",
        model_family="interest_rate",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="reference_index_fixing",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="sum_coupon_period_cashflows",
        maturity_settlement_rule="principal_at_maturity",
        constituents=(normalized_index,),
        state_variables=("coupon_definition", "range_condition", "observed_reference_rate"),
        event_transitions=(
            "observe_reference_fixing",
            "evaluate_range_coupon",
            "settle_coupon_period",
            "repay_principal_at_maturity",
        ),
        event_machine=_derive_event_machine(
            (
                "observe_reference_fixing",
                "evaluate_range_coupon",
                "settle_coupon_period",
                "repay_principal_at_maturity",
            ),
            state_dependence="schedule_dependent",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Discount curve used to present-value the coupon and principal cashflows.",
            capability="discount_curve",
            aliases=("discount", "yield_curve"),
            connector_hint="Provide the funding or discount curve for the payout currency.",
            allowed_provenance=("observed", "derived"),
        ),
        SemanticMarketInputSpec(
            input_id="forward_curve",
            description="Forward curve used to project the reference index on future observation dates.",
            capability="forward_curve",
            aliases=("forecast_curve", "reference_curve"),
            connector_hint="Provide the forward curve for the reference index.",
            derivable_from=("discount_curve",),
            allowed_provenance=("observed", "derived"),
        ),
        SemanticMarketInputSpec(
            input_id="fixing_history",
            description="Historical fixing time series for already observed coupon periods.",
            aliases=("rate_fixings", "fixings", "rate_history"),
            connector_hint="Provide past fixings when any observation date is in the past.",
            allowed_provenance=("observed", "derived", "user_supplied"),
        ),
    )

    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("range_accrual_contract",),
        universal_checks=(
            "reference_index_present",
            "coupon_definition_present",
            "range_condition_present",
            "observation_schedule_present",
        ),
        semantic_checks=(
            "coupon_only_accrues_when_fixing_in_range",
            "fixing_history_bound_to_past_schedule_points",
            "principal_redeems_at_maturity",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_index_range_accrual",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_range_accrual_contract",
            "emit_bounded_semantic_blueprint",
        ),
        blocked_by=(),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


_SWAPTION_EXERCISE_VALUE_CONVENTION = "positive_payer_underlying_swap_npv"
_SWAPTION_EXERCISE_VALUE_TRANSITIONS = (
    "price_swaption_at_exercise", "value_at_exercise"
)
_SWAPTION_EXERCISE_VALUE_TERMS = frozenset({
    "exercise_value_convention", "payer_receiver", "is_payer",
    "currency", "notional", "fixed_coupon", "fixed_coupon_unit",
    "settle_date", "swap_start", "swap_end", "swap_frequency",
    "fixed_leg_day_count", "floating_frequency", "float_leg_day_count",
    "model_time_day_count", "rate_index", "discount_curve_name",
    "forecast_curve_name", "black_vol_surface_id", "comparison_model_name",
    "comparison_model_parameter_set", "comparison_mean_reversion",
    "comparison_sigma", "comparison_sigma_unit", "comparison_quote_family",
    "comparison_quote_convention", "comparison_quote_subject",
    "valuation_measure", "output_unit", "output_currency", "tolerance_unit",
})


def _swaption_exercise_value_term_errors(
    term_fields: Mapping[str, object],
    *,
    exercise_style: str,
    observation_schedule: tuple[str, ...],
) -> tuple[str, ...]:
    """Check the bounded exercise-value identity without assuming settlement."""
    errors: list[str] = []
    if term_fields.get("exercise_value_convention") != _SWAPTION_EXERCISE_VALUE_CONVENTION:
        errors.append(
            "Swaption exercise-value mode requires exercise_value_convention "
            f"`{_SWAPTION_EXERCISE_VALUE_CONVENTION}`."
        )
    if exercise_style != "european" or len(observation_schedule) != 1:
        errors.append(
            "Swaption exercise-value mode requires exactly one European exercise date."
        )
    if term_fields.get("payer_receiver") != "payer" or (
        "is_payer" in term_fields and term_fields["is_payer"] is not True
    ):
        errors.append("Swaption exercise-value mode requires explicit payer direction.")
    # Only the bounded scalar vocabulary is meaningful here. A substring
    # check would allow aliases such as cash_settled and nested declarations.
    unsupported = sorted(
        str(key) for key, value in term_fields.items()
        if key not in _SWAPTION_EXERCISE_VALUE_TERMS
        or not isinstance(value, (str, int, float))
    )
    if unsupported:
        errors.append(
            "Swaption exercise-value mode requires supported scalar fields. Invalid fields: "
            + ", ".join(unsupported)
            + "."
        )
    return tuple(errors)


def make_rate_style_swaption_contract(
    *,
    description: str,
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "analytical",
    exercise_style: str = "european",
    term_fields: Mapping[str, object] | None = None,
) -> SemanticContract:
    """Construct legacy swaption or explicitly bounded exercise-value semantics."""
    schedule = _normalize_schedule(observation_schedule)
    if not schedule:
        raise ValueError("Rate-style swaption contract requires an exercise schedule.")
    normalized_exercise = str(exercise_style).strip().lower()
    if normalized_exercise not in {"european", "bermudan"}:
        raise ValueError("Rate-style swaption contract only supports european or bermudan exercise.")
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "rate_style_swaption",
        preferred_method=preferred_method,
        exercise_style=normalized_exercise,
    )
    normalized_term_fields = _freeze_mapping(term_fields)
    exercise_value_only = "exercise_value_convention" in normalized_term_fields
    if exercise_value_only:
        mode_errors = _swaption_exercise_value_term_errors(
            normalized_term_fields,
            exercise_style=normalized_exercise,
            observation_schedule=schedule,
        )
        if mode_errors:
            raise ValueError(" ".join(mode_errors))
    settlement_rule = (
        "exercise_value_only" if exercise_value_only else "cash_settle_at_exercise"
    )
    event_transitions = (
        _SWAPTION_EXERCISE_VALUE_TRANSITIONS
        if exercise_value_only
        else ("price_swaption_at_exercise", "settle_at_exercise")
    )

    product = SemanticProductSemantics(
        semantic_id="rate_style_swaption",
        semantic_version="c2.1",
        instrument_class="swaption",
        instrument_aliases=("swaption", "rate_style_swaption", "bermudan_swaption"),
        payoff_family="swaption",
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=() if exercise_value_only else schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="single_curve_rate_style",
        payoff_rule="swaption_exercise_payoff",
        settlement_rule=settlement_rule,
        payoff_traits=("floating_coupons", "vol_surface_dependence"),
        observables=(
            ObservableSpec(
                observable_id="forward_swap_rate",
                observable_type="forward_rate",
                description="Observed or implied forward/par swap rate at exercise.",
                source="forward_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="discount_curve_state",
                observable_type="discount_curve",
                description=(
                    "Discount curve state used to value the underlying swap at exercise."
                    if exercise_value_only
                    else "Discount curve state used to settle the exercised swaption."
                ),
                source="discount_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="exercise_date",
                kind="contract_memory",
                description="Exercise date carried through schedule-dependent swaption semantics.",
                source_observables=(),
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="swap_rate",
                kind="event_state",
                description="Observed swap rate used for exercise payoff evaluation.",
                source_observables=("forward_swap_rate",),
                tags=("schedule_state", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id=(
                    "exercise_value" if exercise_value_only else "exercise_cash_settlement"
                ),
                settle_date_rule=(
                    "exercise_date" if exercise_value_only else "cash_settle_at_exercise"
                ),
                amount_expression=(
                    _SWAPTION_EXERCISE_VALUE_CONVENTION
                    if exercise_value_only else "swaption_exercise_payoff"
                ),
                settlement_kind="valuation" if exercise_value_only else "cash",
                trigger="holder_exercises_swaption",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="holder_max",
            controller_role="holder",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("exercise", "continue"),
            description="Holder exercise decision on the swaption exercise schedule.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="decision_dates",
        ),
        exercise_style=normalized_exercise,
        path_dependence="schedule_dependent",
        schedule_dependence=True,
        state_dependence="schedule_dependent",
        model_family="interest_rate",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="exercise_date",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="",
        maturity_settlement_rule=settlement_rule,
        constituents=(),
        state_variables=("exercise_date", "swap_rate"),
        event_transitions=event_transitions,
        term_fields=normalized_term_fields,
        event_machine=_derive_event_machine(
            event_transitions,
            state_dependence="schedule_dependent",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for swaption cashflows.",
            capability="discount_curve",
            aliases=("discount", "yield_curve"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="forward_curve",
            description="Forward curve for the underlying swap.",
            capability="forward_curve",
            aliases=("forecast_curve", "forward_rate_curve"),
            connector_hint="Provide the underlying swap forward curve.",
            derivable_from=("discount_curve",),
            allowed_provenance=("observed", "derived"),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Implied volatility surface for the swaption.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide the swaption volatility surface.",
            allowed_provenance=("observed",),
        ),
    )
    optional_inputs: tuple[SemanticMarketInputSpec, ...] = ()
    derivable_inputs: tuple[str, ...] = ()
    estimation_policy: tuple[str, ...] = ()
    calibration = None
    comparison_model_name = str(
        normalized_term_fields.get("comparison_model_name") or ""
    ).strip().lower()
    explicit_comparison_parameters = (
        "comparison_mean_reversion" in normalized_term_fields
        and "comparison_sigma" in normalized_term_fields
    )
    if normalized_method in {"rate_tree", "monte_carlo"} or comparison_model_name == "hull_white_1f":
        optional_inputs = (
            SemanticMarketInputSpec(
                input_id="model_parameters",
                description="Calibrated Hull-White parameter set when already available.",
                capability="model_parameters",
                aliases=("hull_white_parameters", "model_parameter_set"),
                connector_hint="Use calibrated Hull-White model parameters when the market snapshot already carries them.",
                derivable_from=("discount_curve", "black_vol_surface"),
                allowed_provenance=("observed", "derived", "calibrated"),
            ),
        )
        derivable_inputs = ("model_parameters",)
        estimation_policy = ("derive_hull_white_parameters_from_swaption_quotes",)
        if normalized_method in {"rate_tree", "monte_carlo"} or not explicit_comparison_parameters:
            try:
                from trellis.agent.calibration_contract import hull_white_calibration_contract

                calibration = hull_white_calibration_contract(fitting="swaption")
            except Exception:
                calibration = None
    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        optional_inputs=optional_inputs,
        derivable_inputs=derivable_inputs,
        estimation_policy=estimation_policy,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("rate_style_swaption_contract",),
        universal_checks=(
            "exercise_schedule_present",
            "swaption_settlement_rule_present",
            "forward_curve_present",
        ),
        semantic_checks=(
            "exercise_payoff_derived_from_schedule",
            "settlement_occurs_at_exercise",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_curve_rate_style_swaption",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_rate_style_swaption_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
        calibration=calibration,
    )


_PHYSICAL_BERMUDAN_FREQUENCIES = frozenset(
    {"annual", "semiannual", "semi_annual", "quarterly", "monthly"}
)
_PHYSICAL_BERMUDAN_COUPON_DAY_COUNTS = frozenset(
    {
        "ACT/360",
        "ACT/365",
        "ACT/365F",
        "ACT/ACT",
        "ACT/ACT ISDA",
        "30/360",
        "30E/360",
        "30E/360 ISDA",
        "ACT/365.25",
        "BUS/252",
        "1/1",
    }
)
_PHYSICAL_BERMUDAN_CALENDARS = frozenset(
    {
        "WeekendOnly",
        "weekend_only",
        "USSettlement",
        "UKSettlement",
        "TARGET",
        "Tokyo",
        "Sydney",
        "Toronto",
        "Zurich",
        "Brazil",
    }
)
_PHYSICAL_BERMUDAN_BUSINESS_DAY_ADJUSTMENTS = frozenset(
    {
        "unadjusted",
        "following",
        "modified_following",
        "preceding",
        "modified_preceding",
    }
)
_PHYSICAL_BERMUDAN_STUB_RULES = frozenset(
    {
        "short_first",
        "short_initial",
        "short_last",
        "short_final",
        "long_first",
        "long_initial",
        "long_last",
        "long_final",
    }
)
_PHYSICAL_BERMUDAN_ROLL_CONVENTIONS = frozenset({"none", "eom", "imm"})


def _physical_bermudan_authored_string(
    value: object,
    *,
    name: str,
    choices: frozenset[str] | None = None,
) -> str:
    """Return one exact authored string without repairing its spelling."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{name} must be an exact non-blank string without surrounding whitespace")
    if choices is not None and value not in choices:
        raise ValueError(f"{name} must be one of: {', '.join(sorted(choices))}")
    return value


def _physical_bermudan_authored_number(value: object, *, name: str) -> float:
    """Return one finite authored real number, rejecting bool and numeric text."""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{name} must be an authored finite number")
    normalized = float(value)
    if not math.isfinite(normalized):
        raise ValueError(f"{name} must be an authored finite number")
    return normalized


def _physical_bermudan_authored_integer(
    value: object,
    *,
    name: str,
    positive: bool = False,
) -> int:
    """Return one exact authored integer, rejecting Python's bool subtype."""
    if isinstance(value, bool) or not isinstance(value, int):
        qualifier = "positive" if positive else "non-negative"
        raise ValueError(f"{name} must be an authored {qualifier} integer")
    if (positive and value <= 0) or (not positive and value < 0):
        qualifier = "positive" if positive else "non-negative"
        raise ValueError(f"{name} must be an authored {qualifier} integer")
    return value


def _physical_bermudan_authored_date(value: object, *, name: str) -> str:
    """Return one exact ISO date string from an authored string or date."""
    if type(value) is date:
        return value.isoformat()
    if not isinstance(value, str) or value != value.strip():
        raise ValueError(f"{name} must be an ISO YYYY-MM-DD date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be an ISO YYYY-MM-DD date") from None
    if parsed.isoformat() != value:
        raise ValueError(f"{name} must be an ISO YYYY-MM-DD date")
    return value


def make_physical_bermudan_swaption_contract(
    *,
    description: str,
    exercise_dates: tuple[object, ...] | list[object],
    exercise_to_swap_start: tuple[tuple[object, object], ...] | list[tuple[object, object]],
    swap_maturity: object,
    notional: float,
    fixed_rate: float,
    payer_receiver: str,
    settlement_type: str,
    currency: str,
    discount_curve_id: str,
    forecast_curve_id: str,
    hull_white_parameter_source: str,
    fixed_frequency: str,
    fixed_day_count: str,
    fixed_calendar_name: str,
    fixed_business_day_adjustment: str,
    fixed_stub_rule: str,
    fixed_roll_convention: str,
    fixed_payment_lag_business_days: int,
    floating_frequency: str,
    floating_day_count: str,
    floating_calendar_name: str,
    floating_business_day_adjustment: str,
    floating_stub_rule: str,
    floating_roll_convention: str,
    floating_fixing_lag_business_days: int,
    floating_reset_lag_business_days: int,
    floating_payment_lag_business_days: int,
    floating_rate_index: str,
    floating_compounding: str,
    floating_gearing: float,
    floating_spread: float,
    model_time_day_count: str,
    model_time_calendar_name: str,
    projection_policy: str,
    lattice_steps: int,
    lattice_date_tolerance_days: int,
    preferred_method: str = "rate_tree",
) -> SemanticContract:
    """Construct the strict physical, dual-curve Bermudan swaption contract.

    Every authored economic term is required.  This constructor deliberately
    has no convention, curve, model-parameter, or settlement defaults because
    those omissions materially change the value of a physically settled
    co-terminal swap tail.
    """
    if not isinstance(exercise_dates, (tuple, list)):
        raise ValueError("exercise_dates must be an explicit ordered sequence")
    authored_exercise_dates = tuple(exercise_dates)
    schedule = tuple(
        _physical_bermudan_authored_date(value, name=f"exercise_dates[{index}]")
        for index, value in enumerate(authored_exercise_dates)
    )
    if len(schedule) < 2:
        raise ValueError(
            "Physical Bermudan swaption contract requires at least two exercise dates."
        )
    if len(set(schedule)) != len(authored_exercise_dates):
        raise ValueError(
            "Physical Bermudan swaption exercise dates must be non-blank and unique."
        )
    if not isinstance(exercise_to_swap_start, (tuple, list)):
        raise ValueError("exercise_to_swap_start must be an explicit ordered sequence")
    normalized_mapping: list[tuple[str, str]] = []
    for index, pair in enumerate(exercise_to_swap_start):
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError(
                "exercise_to_swap_start must contain explicit (exercise_date, swap_start_date) pairs."
            )
        normalized_mapping.append(
            (
                _physical_bermudan_authored_date(
                    pair[0], name=f"exercise_to_swap_start[{index}][0]"
                ),
                _physical_bermudan_authored_date(
                    pair[1], name=f"exercise_to_swap_start[{index}][1]"
                ),
            )
        )
    if tuple(item[0] for item in normalized_mapping) != schedule:
        raise ValueError(
            "exercise_to_swap_start must map every authored exercise date exactly once and in order"
        )
    normalized_maturity = _physical_bermudan_authored_date(
        swap_maturity,
        name="swap_maturity",
    )

    normalized_strings = {
        "payer_receiver": _physical_bermudan_authored_string(
            payer_receiver, name="payer_receiver", choices=frozenset({"payer", "receiver"})
        ),
        "settlement_type": _physical_bermudan_authored_string(
            settlement_type, name="settlement_type", choices=frozenset({"physical"})
        ),
        "currency": _physical_bermudan_authored_string(currency, name="currency"),
        "discount_curve_id": _physical_bermudan_authored_string(
            discount_curve_id, name="discount_curve_id"
        ),
        "forecast_curve_id": _physical_bermudan_authored_string(
            forecast_curve_id, name="forecast_curve_id"
        ),
        "hull_white_parameter_source": _physical_bermudan_authored_string(
            hull_white_parameter_source, name="hull_white_parameter_source"
        ),
        "fixed_frequency": _physical_bermudan_authored_string(
            fixed_frequency,
            name="fixed_frequency",
            choices=_PHYSICAL_BERMUDAN_FREQUENCIES,
        ),
        "fixed_day_count": _physical_bermudan_authored_string(
            fixed_day_count,
            name="fixed_day_count",
            choices=_PHYSICAL_BERMUDAN_COUPON_DAY_COUNTS,
        ),
        "fixed_calendar_name": _physical_bermudan_authored_string(
            fixed_calendar_name,
            name="fixed_calendar_name",
            choices=_PHYSICAL_BERMUDAN_CALENDARS,
        ),
        "fixed_business_day_adjustment": _physical_bermudan_authored_string(
            fixed_business_day_adjustment,
            name="fixed_business_day_adjustment",
            choices=_PHYSICAL_BERMUDAN_BUSINESS_DAY_ADJUSTMENTS,
        ),
        "fixed_stub_rule": _physical_bermudan_authored_string(
            fixed_stub_rule,
            name="fixed_stub_rule",
            choices=_PHYSICAL_BERMUDAN_STUB_RULES,
        ),
        "fixed_roll_convention": _physical_bermudan_authored_string(
            fixed_roll_convention,
            name="fixed_roll_convention",
            choices=_PHYSICAL_BERMUDAN_ROLL_CONVENTIONS,
        ),
        "floating_frequency": _physical_bermudan_authored_string(
            floating_frequency,
            name="floating_frequency",
            choices=_PHYSICAL_BERMUDAN_FREQUENCIES,
        ),
        "floating_day_count": _physical_bermudan_authored_string(
            floating_day_count,
            name="floating_day_count",
            choices=_PHYSICAL_BERMUDAN_COUPON_DAY_COUNTS,
        ),
        "floating_calendar_name": _physical_bermudan_authored_string(
            floating_calendar_name,
            name="floating_calendar_name",
            choices=_PHYSICAL_BERMUDAN_CALENDARS,
        ),
        "floating_business_day_adjustment": _physical_bermudan_authored_string(
            floating_business_day_adjustment,
            name="floating_business_day_adjustment",
            choices=_PHYSICAL_BERMUDAN_BUSINESS_DAY_ADJUSTMENTS,
        ),
        "floating_stub_rule": _physical_bermudan_authored_string(
            floating_stub_rule,
            name="floating_stub_rule",
            choices=_PHYSICAL_BERMUDAN_STUB_RULES,
        ),
        "floating_roll_convention": _physical_bermudan_authored_string(
            floating_roll_convention,
            name="floating_roll_convention",
            choices=_PHYSICAL_BERMUDAN_ROLL_CONVENTIONS,
        ),
        "floating_rate_index": _physical_bermudan_authored_string(
            floating_rate_index, name="floating_rate_index"
        ),
        "floating_compounding": _physical_bermudan_authored_string(
            floating_compounding,
            name="floating_compounding",
            choices=frozenset({"simple"}),
        ),
        "model_time_day_count": _physical_bermudan_authored_string(
            model_time_day_count,
            name="model_time_day_count",
            choices=frozenset({"ACT/365F"}),
        ),
        "model_time_calendar_name": _physical_bermudan_authored_string(
            model_time_calendar_name,
            name="model_time_calendar_name",
            choices=_PHYSICAL_BERMUDAN_CALENDARS,
        ),
        "projection_policy": _physical_bermudan_authored_string(
            projection_policy,
            name="projection_policy",
            choices=frozenset({"static_additive_forward_basis"}),
        ),
    }
    if (
        len(normalized_strings["currency"]) != 3
        or not normalized_strings["currency"].isascii()
        or not normalized_strings["currency"].isalpha()
        or normalized_strings["currency"] != normalized_strings["currency"].upper()
    ):
        raise ValueError("currency must be exactly three uppercase ASCII letters")
    if normalized_strings["discount_curve_id"] == normalized_strings["forecast_curve_id"]:
        raise ValueError("discount_curve_id and forecast_curve_id must identify separate curves")
    if normalized_strings["floating_rate_index"] != normalized_strings["forecast_curve_id"]:
        raise ValueError("floating_rate_index must exactly match forecast_curve_id")

    normalized_notional = _physical_bermudan_authored_number(notional, name="notional")
    if normalized_notional <= 0.0:
        raise ValueError("notional must be positive")
    normalized_fixed_rate = _physical_bermudan_authored_number(
        fixed_rate, name="fixed_rate"
    )
    normalized_gearing = _physical_bermudan_authored_number(
        floating_gearing, name="floating_gearing"
    )
    normalized_spread = _physical_bermudan_authored_number(
        floating_spread, name="floating_spread"
    )
    normalized_integer_terms = {
        "fixed_payment_lag_business_days": _physical_bermudan_authored_integer(
            fixed_payment_lag_business_days, name="fixed_payment_lag_business_days"
        ),
        "floating_fixing_lag_business_days": _physical_bermudan_authored_integer(
            floating_fixing_lag_business_days,
            name="floating_fixing_lag_business_days",
        ),
        "floating_reset_lag_business_days": _physical_bermudan_authored_integer(
            floating_reset_lag_business_days,
            name="floating_reset_lag_business_days",
        ),
        "floating_payment_lag_business_days": _physical_bermudan_authored_integer(
            floating_payment_lag_business_days,
            name="floating_payment_lag_business_days",
        ),
        "lattice_steps": _physical_bermudan_authored_integer(
            lattice_steps, name="lattice_steps", positive=True
        ),
        "lattice_date_tolerance_days": _physical_bermudan_authored_integer(
            lattice_date_tolerance_days, name="lattice_date_tolerance_days"
        ),
    }

    parsed_maturity = date.fromisoformat(normalized_maturity)
    if date.fromisoformat(schedule[-1]) >= parsed_maturity:
        raise ValueError("swap_maturity must follow every exercise date")
    for exercise_text, start_text in normalized_mapping:
        exercise_date = date.fromisoformat(exercise_text)
        start_date = date.fromisoformat(start_text)
        if start_date < exercise_date:
            raise ValueError("swap-start dates cannot precede their exercise dates")
        if start_date >= parsed_maturity:
            raise ValueError("co-terminal swap starts must precede swap_maturity")

    definition, surface, normalized_method = _resolve_registered_family_surface(
        "physical_bermudan_swaption",
        preferred_method=preferred_method,
    )
    terms = _freeze_mapping(
        {
            "notional": normalized_notional,
            "fixed_rate": normalized_fixed_rate,
            "exercise_dates": schedule,
            "exercise_to_swap_start": tuple(normalized_mapping),
            "swap_maturity": normalized_maturity,
            **normalized_strings,
            **normalized_integer_terms,
            "floating_gearing": normalized_gearing,
            "floating_spread": normalized_spread,
        }
    )

    product = SemanticProductSemantics(
        semantic_id="physical_bermudan_swaption",
        semantic_version="c1.0",
        instrument_class="physical_bermudan_swaption",
        instrument_aliases=(
            "physical_bermudan_swaption",
            "strict_physical_bermudan_swaption",
        ),
        payoff_family="physical_bermudan_swaption",
        derivative_family="swaption",
        underlying=SemanticUnderlyingAxes(
            asset_class="rate",
            identifiers=(normalized_strings["floating_rate_index"],),
        ),
        conventions=ConventionEnv(
            calendar=normalized_strings["fixed_calendar_name"],
            business_day_convention=normalized_strings["fixed_business_day_adjustment"],
            day_count_convention=normalized_strings["model_time_day_count"],
            payment_currency=normalized_strings["currency"],
            reporting_currency=normalized_strings["currency"],
            tags=("fixed_and_floating_leg_conventions_in_term_fields",),
        ),
        timeline=_default_semantic_timeline(
            schedule,
            includes_decision=True,
            settlement_dates=schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="dual_curve_co_terminal_swap_tails",
        payoff_rule="co_terminal_fixed_float_swap_tail_exercise_value",
        settlement_rule="physical_swap_delivery_at_exercise",
        payoff_traits=(
            "physical_settlement",
            "co_terminal_swap_tails",
            "dual_curve_projection",
            "strict_conventions",
            "named_hull_white_parameters",
            "bermudan_exercise",
        ),
        observables=(
            ObservableSpec(
                observable_id="discount_curve_state",
                observable_type="discount_curve",
                source="discount_curve",
                schedule_role="decision_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="forecast_curve_state",
                observable_type="forward_curve",
                source="forecast_curve",
                schedule_role="decision_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="co_terminal_swap_tail_value",
                observable_type="fixed_float_swap_value",
                source="discount_and_forecast_curve_projection",
                schedule_role="decision_dates",
                availability_phase="determination",
                dependencies=("discount_curve_state", "forecast_curve_state"),
            ),
        ),
        state_fields=(
            StateField(
                field_name="exercise_date",
                kind="contract_memory",
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="co_terminal_swap_tail_value",
                kind="event_state",
                source_observables=("co_terminal_swap_tail_value",),
                tags=("schedule_state", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="physical_swap_delivery",
                settle_date_rule="physical_swap_delivery_at_exercise",
                amount_expression="deliver_authored_fixed_for_floating_swap_tail",
                currency=normalized_strings["currency"],
                settlement_kind="physical",
                trigger="holder_exercises_swaption",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="holder_max",
            controller_role="holder",
            decision_phase="decision",
            schedule_role="decision_dates",
            admissible_actions=("exercise", "continue"),
            description="Holder chooses physical delivery or continuation at authored dates.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="decision_dates",
        ),
        term_fields=terms,
        exercise_style="bermudan",
        path_dependence="schedule_dependent",
        schedule_dependence=True,
        state_dependence="schedule_dependent",
        model_family="interest_rate",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="authored_exercise_to_swap_start_mapping",
        maturity_settlement_rule="physical_swap_delivery_at_exercise",
        state_variables=("exercise_date", "co_terminal_swap_tail_value"),
        event_transitions=(
            "value_authored_co_terminal_swap_tail",
            "holder_exercise_or_continue",
            "deliver_swap_tail_on_exercise",
        ),
        event_machine=_derive_event_machine(
            (
                "value_authored_co_terminal_swap_tail",
                "holder_exercise_or_continue",
                "deliver_swap_tail_on_exercise",
            ),
            state_dependence="schedule_dependent",
        ),
    )
    contract = _semantic_contract_from_sections(
        product=product,
        required_inputs=(
            SemanticMarketInputSpec(
                input_id="discount_curve",
                description="Named curve used to discount both swap legs.",
                capability="discount_curve",
                aliases=("discount", "ois_curve"),
                connector_hint="Resolve exactly term_fields.discount_curve_id.",
                allowed_provenance=("observed",),
            ),
            SemanticMarketInputSpec(
                input_id="forecast_curve",
                description="Named curve used to project floating coupons.",
                capability="forward_curve",
                aliases=("forward_curve", "projection_curve"),
                connector_hint="Resolve exactly term_fields.forecast_curve_id without discount-curve fallback.",
                allowed_provenance=("observed",),
            ),
            SemanticMarketInputSpec(
                input_id="hull_white_parameters",
                description="Named Hull-White one-factor parameter set.",
                capability="model_parameters",
                aliases=("model_parameters", "hull_white_parameter_set"),
                connector_hint="Resolve exactly term_fields.hull_white_parameter_source.",
                allowed_provenance=("observed", "calibrated"),
            ),
        ),
        derivable_inputs=(),
        estimation_policy=(),
        provenance_requirements=(
            "discount_and_forecast_curves_are_named_observations",
            "hull_white_parameters_are_named_observed_or_calibrated_inputs",
        ),
        missing_data_error_policy=(
            "fail_before_pricing_when_any_named_curve_or_parameter_source_is_absent",
        ),
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("physical_bermudan_swaption_contract",),
        universal_checks=(
            "authored_exercise_to_swap_start_mapping_present",
            "physical_settlement_only",
            "discount_and_forecast_curve_identities_present",
            "named_hull_white_parameter_source_present",
            "fixed_and_floating_leg_conventions_complete",
        ),
        semantic_checks=(
            "each_exercise_uses_its_own_co_terminal_swap_tail",
            "floating_leg_uses_named_forecast_curve",
            "both_legs_use_authored_conventions",
            "no_european_or_black_fallback",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_curve_co_terminal_swap_tail",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "validate_physical_bermudan_swaption_contract",
            "emit_strict_dual_curve_lattice_blueprint",
        ),
        blocked_by=(),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )
    return dataclasses.replace(
        contract,
        methods=dataclasses.replace(
            contract.methods,
            method_limitations=(
                "Only physically settled co-terminal swap tails are admitted.",
                "The lattice route requires explicit named Hull-White parameters.",
                "No European closed-form or implied-volatility fallback is admitted.",
            ),
        ),
    )


def make_period_rate_option_strip_contract(
    *,
    description: str,
    instrument_class: str,
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "analytical",
    term_fields: Mapping[str, Any] | None = None,
) -> SemanticContract:
    """Construct a schedule-driven period rate-option strip semantic contract."""
    normalized_instrument = str(instrument_class or "").strip().lower()
    wrapper_profile = _RATE_CAP_FLOOR_WRAPPER_PROFILES.get(normalized_instrument)
    if wrapper_profile is None:
        raise ValueError("Rate cap/floor strip contract requires instrument_class `cap` or `floor`.")
    schedule = _normalize_schedule(observation_schedule)
    if not schedule:
        raise ValueError("Rate cap/floor strip contract requires a schedule or structural schedule placeholder.")
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "period_rate_option_strip",
        preferred_method=preferred_method,
    )
    option_type = str(wrapper_profile["option_type"])
    schedule_authority = (
        "explicit_schedule"
        if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", item) for item in schedule)
        else "structural_placeholder"
    )

    product = SemanticProductSemantics(
        semantic_id="period_rate_option_strip",
        semantic_version="c2.1",
        instrument_class=normalized_instrument,
        instrument_aliases=(
            "period_rate_option_strip",
            normalized_instrument,
        ),
        payoff_family="period_rate_option_strip",
        derivative_family="option",
        underlying=SemanticUnderlyingAxes(asset_class="rate"),
        option_type=option_type,
        timeline=_default_semantic_timeline(
            schedule,
            settlement_dates=tuple((term_fields or {}).get("payment_dates") or schedule),
            state_update_dates=schedule,
        ),
        underlier_structure="single_curve_rate_style",
        payoff_rule="period_rate_option_strip_payoff",
        settlement_rule="coupon_period_cash_settlement",
        payoff_traits=("floating_coupons", "period_option_strip", "vol_surface_dependence"),
        observables=(
            ObservableSpec(
                observable_id="forward_rate_fixing",
                observable_type="forward_rate",
                description="Observed or projected forward rate at each caplet/floorlet fixing date.",
                source="forward_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="discount_curve_state",
                observable_type="discount_curve",
                description="Discount curve state used to value each period option cashflow.",
                source="discount_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="strip_schedule",
                kind="contract_memory",
                description="Ordered caplet/floorlet strip schedule carried through valuation.",
                source_observables=(),
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="forward_rate",
                kind="event_state",
                description="Observed forward rate used to price the current period option.",
                source_observables=("forward_rate_fixing",),
                tags=("schedule_state", "recombining_safe"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id=str(wrapper_profile["obligation_id"]),
                settle_date_rule="coupon_period_cash_settlement",
                amount_expression=str(wrapper_profile["amount_expression"]),
                settlement_kind="cash",
                trigger="period_option_in_the_money",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="identity",
            controller_role="none",
            decision_phase="decision",
            schedule_role="",
            admissible_actions=(),
            description="Cap/floor strip semantics are automatic and have no strategic controller.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        term_fields=_freeze_mapping(
            {
                **dict(term_fields or {}),
                "option_type": option_type,
                "schedule_authority": schedule_authority,
            }
        ),
        exercise_style="none",
        path_dependence="schedule_dependent",
        schedule_dependence=True,
        state_dependence="schedule_dependent",
        model_family="interest_rate",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="caplet_or_floorlet_schedule",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="sum_period_option_cashflows",
        maturity_settlement_rule="coupon_period_cash_settlement",
        constituents=(),
        state_variables=("strip_schedule", "forward_rate"),
        event_transitions=(
            "observe_forward_rate",
            "price_period_option",
            "settle_coupon_period",
        ),
        event_machine=_derive_event_machine(
            (
                "observe_forward_rate",
                "price_period_option",
                "settle_coupon_period",
            ),
            state_dependence="schedule_dependent",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Risk-free discount curve for caplet/floorlet settlement cashflows.",
            capability="discount_curve",
            aliases=("discount", "yield_curve"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="forward_curve",
            description="Forward curve used to project period fixing rates.",
            capability="forward_curve",
            aliases=("forecast_curve", "forward_rate_curve"),
            connector_hint="Provide the forward curve for the referenced rate index.",
            derivable_from=("discount_curve",),
            allowed_provenance=("observed", "derived"),
        ),
        SemanticMarketInputSpec(
            input_id="black_vol_surface",
            description="Volatility surface used to price caplets or floorlets.",
            capability="black_vol_surface",
            aliases=("vol_surface", "volatility_surface"),
            connector_hint="Provide the cap/floor volatility surface.",
            allowed_provenance=("observed",),
        ),
    )

    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("period_rate_option_strip_contract",),
        universal_checks=(
            "observation_schedule_present",
            "forward_curve_present",
            "settlement_rule_present",
        ),
        semantic_checks=(
            "period_option_strip_prices_each_schedule_point",
            "coupon_periods_settle_in_schedule_order",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_curve_rate_option_strip",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_period_rate_option_strip_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )
def make_credit_default_swap_contract(
    *,
    description: str,
    observation_schedule: tuple[str, ...] | list[str],
    preferred_method: str = "analytical",
    reference_entities: tuple[str, ...] | list[str] = (),
) -> SemanticContract:
    """Construct a generic single-name CDS semantic contract."""
    schedule = _normalize_schedule(observation_schedule)
    reference_names = _tuple(reference_entities)
    if not schedule:
        raise ValueError("Credit default swap contract requires a premium or maturity schedule.")
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "credit_default_swap",
        preferred_method=preferred_method,
    )

    product = SemanticProductSemantics(
        semantic_id="credit_default_swap",
        semantic_version="c2.1",
        instrument_class="cds",
        instrument_aliases=("cds", "credit_default_swap", "single_name_cds"),
        payoff_family=EVENT_TRIGGERED_TWO_LEGGED_CONTRACT_FAMILY,
        timeline=_default_semantic_timeline(
            schedule,
            settlement_dates=schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="single_reference_entity",
        payoff_rule=SCHEDULED_LEG_PLUS_TRIGGER_LEG_RULE,
        settlement_rule=SCHEDULED_PAYMENTS_AND_TRIGGER_SETTLEMENT_RULE,
        payoff_traits=(
            "credit_spread_dependence",
            "default_contingent",
            "scheduled_leg",
            "trigger_leg",
        ),
        observables=(
            ObservableSpec(
                observable_id="event_trigger_process",
                observable_type="credit_curve",
                description="Event-trigger term structure for the single reference entity.",
                source="credit_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
            ObservableSpec(
                observable_id="scheduled_leg_payment_schedule",
                observable_type="cashflow_schedule",
                description="Scheduled-leg payment schedule used for accrual and settlement.",
                source="contract_terms",
                schedule_role="observation_dates",
                availability_phase="determination",
            ),
        ),
        state_fields=(
            StateField(
                field_name="event_trigger_state",
                kind="event_state",
                description=(
                    "Event-trigger state used to price the scheduled and trigger legs."
                ),
                source_observables=("event_trigger_process",),
                tags=("terminal_markov", "schedule_state"),
            ),
            StateField(
                field_name="scheduled_leg_schedule",
                kind="contract_memory",
                description=(
                    "Scheduled payment schedule shared by analytical and Monte Carlo routes."
                ),
                source_observables=("scheduled_leg_payment_schedule",),
                tags=("schedule_state", "recombining_safe"),
            ),
            StateField(
                field_name="trigger_indicator",
                kind="contract_memory",
                description="Pathwise event indicator used by Monte Carlo trigger sampling.",
                source_observables=("event_trigger_process",),
                tags=("pathwise_only", "schedule_state"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id=SCHEDULED_LEG_OBLIGATION_ID,
                settle_date_rule=SCHEDULED_PAYMENTS_AND_TRIGGER_SETTLEMENT_RULE,
                amount_expression="scheduled_leg_coupon_stream",
                settlement_kind="cash",
                trigger="survive_to_payment",
                provenance="semantic_contract",
            ),
            ObligationSpec(
                obligation_id=TRIGGER_LEG_OBLIGATION_ID,
                settle_date_rule=SCHEDULED_PAYMENTS_AND_TRIGGER_SETTLEMENT_RULE,
                amount_expression="trigger_leg_loss_payment",
                settlement_kind="cash",
                trigger="event_before_maturity",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="identity",
            controller_role="none",
            decision_phase="decision",
            schedule_role="",
            admissible_actions=(),
            description="Single-name CDS semantics are automatic and have no strategic controller.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        exercise_style="none",
        path_dependence="schedule_dependent",
        schedule_dependence=True,
        state_dependence="schedule_dependent",
        model_family="credit_intensity",
        multi_asset=False,
        observation_schedule=schedule,
        observation_basis="premium_schedule",
        selection_operator="",
        selection_scope="",
        selection_count=0,
        lock_rule="",
        aggregation_rule="",
        maturity_settlement_rule=SCHEDULED_PAYMENTS_AND_TRIGGER_SETTLEMENT_RULE,
        constituents=reference_names,
        state_variables=("event_trigger_state", "scheduled_leg_schedule", "trigger_indicator"),
        event_transitions=(
            "observe_trigger_state",
            "accrue_scheduled_leg",
            "settle_on_trigger_or_maturity",
        ),
        event_machine=_derive_event_machine(
            ("observe_trigger_state", "accrue_scheduled_leg", "settle_on_trigger_or_maturity"),
            state_dependence="schedule_dependent",
        ),
        term_fields=MappingProxyType(
            {
                "trigger_kind": "credit_event",
                "event_contract_shape": EVENT_TRIGGERED_TWO_LEGGED_CONTRACT_FAMILY,
                "event_measure": "single_reference_entity_default",
            }
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Discount curve used to present-value premium and protection legs.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="credit_curve",
            description="Credit curve exposing single-name survival probabilities.",
            capability="credit_curve",
            aliases=("hazard_curve", "survival_curve"),
            connector_hint="Provide the single-name credit curve for the reference entity.",
            allowed_provenance=("observed", "derived"),
        ),
    )

    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("credit_default_swap_contract",),
        universal_checks=(
            "single_reference_entity_present",
            "premium_or_maturity_schedule_present",
            "scheduled_and_trigger_legs_present",
        ),
        semantic_checks=(
            "scheduled_leg_accrues_on_schedule",
            "trigger_leg_settles_on_event",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("single_name_credit_default_swap",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_credit_default_swap_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


_P006_NTH_TO_DEFAULT_CONTRACT_PROFILE = "p006_bounded_terminal_protection_v1"
_P006_NTH_TO_DEFAULT_EXACT_TERMS = MappingProxyType(
    {
        "day_count": "ACT_360",
        "currency": "USD",
        "copula_family": "gaussian",
        "settlement_rule": "terminal_if_rank_triggers_by_maturity",
        "valuation_measure": "terminal_protection_leg_pv",
        "marginal_credit_policy": "homogeneous_representative_spread",
        "recovery_policy": "homogeneous_common",
        "correlation_policy": "gaussian_equicorrelation",
        "discounting_policy": "deterministic",
        "spread_quote_convention": "decimal_annual_representative_single_name",
        "spread_to_hazard_mapping": "credit_triangle_spread_over_one_minus_recovery",
        "premium_leg": "none",
    }
)
_P006_NTH_TO_DEFAULT_EXACT_NUMERIC_TERMS = MappingProxyType(
    {
        "notional": 5_000_000.0,
        "spread": 0.025,
        "recovery": 0.4,
        "correlation": 0.3,
        "spread_risk_bump": 1.0e-4,
    }
)
_P006_NTH_TO_DEFAULT_EXACT_NAMES = ("A", "B", "C", "D")
_P006_NTH_TO_DEFAULT_EXACT_WEIGHTS = (0.4, 0.2, 0.2, 0.2)
_P006_NTH_TO_DEFAULT_EXACT_OBSERVATION_SCHEDULE = ("2029-11-15",)
_P006_NTH_TO_DEFAULT_EXACT_AUTHORED_STRING_TERMS = MappingProxyType(
    {
        "currency": "USD",
        "day_count": "ACT/360",
        "copula_family": "gaussian",
        "settlement_rule": "terminal_if_rank_triggers_by_maturity",
        "valuation_measure": "terminal_protection_leg_pv",
        "marginal_credit_policy": "homogeneous_representative_spread",
        "recovery_policy": "homogeneous_common",
        "correlation_policy": "gaussian_equicorrelation",
        "discounting_policy": "deterministic",
        "spread_quote_convention": "decimal_annual_representative_single_name",
        "spread_to_hazard_mapping": "credit_triangle_spread_over_one_minus_recovery",
        "premium_leg": "none",
    }
)
_P006_NTH_TO_DEFAULT_ALLOWED_TERM_FIELDS = frozenset(
    {
        "contract_profile",
        "basket_weights",
        *_P006_NTH_TO_DEFAULT_EXACT_TERMS,
        *_P006_NTH_TO_DEFAULT_EXACT_NUMERIC_TERMS,
    }
)
_P006_NTH_TO_DEFAULT_UNSUPPORTED_TERMS = MappingProxyType(
    {
        "name_level_credit_curves": "name-level credit curves",
        "name_level_hazard_rates": "name-level credit hazards",
        "name_level_spreads": "name-level credit spreads",
        "recovery_rates": "recovery vectors",
        "recovery_vector": "recovery vectors",
        "correlation_matrix": "correlation matrices",
        "premium_schedule": "running premium schedules",
    }
)


def _nth_to_default_optional_number(
    value: object | None,
    *,
    name: str,
) -> float | None:
    """Normalize one optional finite nth-to-default economic term."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"Nth-to-default {name} must be a finite number.")
    normalized = float(value)
    if not math.isfinite(normalized):
        raise ValueError(f"Nth-to-default {name} must be a finite number.")
    return normalized


def _nth_to_default_day_count(value: object | None) -> str:
    """Return an enum-style day-count token for semantic and codegen use."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return ""
    enum_name = str(getattr(value, "name", "") or "").strip()
    normalized = enum_name or _normalize_day_count_token(value)
    if normalized not in {"ACT_360", "ACT_365", "THIRTY_360"}:
        raise ValueError("Nth-to-default day_count must be a recognized convention.")
    return normalized


def make_nth_to_default_contract(
    *,
    description: str,
    observation_schedule: tuple[str, ...] | list[str],
    reference_entities: tuple[str, ...] | list[str],
    reference_weights: tuple[float, ...] | list[float] | None = None,
    trigger_rank: int = 1,
    credit_spread: float | None = None,
    notional: float | None = None,
    recovery: float | None = None,
    correlation: float | None = None,
    day_count: object | None = None,
    currency: str = "",
    copula_family: str | None = None,
    settlement_rule: str | None = None,
    valuation_measure: str | None = None,
    marginal_credit_policy: str | None = None,
    recovery_policy: str | None = None,
    correlation_policy: str | None = None,
    discounting_policy: str | None = None,
    spread_quote_convention: str | None = None,
    spread_to_hazard_mapping: str | None = None,
    premium_leg: str | None = None,
    spread_risk_bump: float | None = None,
    contract_profile: str = "",
    preferred_method: str = "copula",
) -> SemanticContract:
    """Construct a terminal name-weighted nth-to-default semantic contract."""
    schedule = _normalize_schedule(observation_schedule)
    reference_names = tuple(str(name).strip() for name in reference_entities)
    if any(not name for name in reference_names):
        raise ValueError("Nth-to-default reference entities must be non-empty.")
    if len(set(reference_names)) != len(reference_names):
        raise ValueError("Nth-to-default reference entities must be unique.")
    normalized_weights: tuple[float, ...] = ()
    if reference_weights is not None:
        normalized_weights = tuple(float(weight) for weight in reference_weights)
        if len(normalized_weights) != len(reference_names):
            raise ValueError(
                "Nth-to-default reference weights must have the same length as reference entities."
            )
        if any(not math.isfinite(weight) for weight in normalized_weights):
            raise ValueError("Nth-to-default reference weights must be finite.")
        if any(weight < 0.0 for weight in normalized_weights):
            raise ValueError("Nth-to-default reference weights must be non-negative.")
        if not math.isclose(sum(normalized_weights), 1.0, rel_tol=0.0, abs_tol=1.0e-10):
            raise ValueError("Nth-to-default reference weights must sum to 1.")
    normalized_spread = None if credit_spread is None else float(credit_spread)
    if normalized_spread is not None and (
        not math.isfinite(normalized_spread) or not 0.0 <= normalized_spread < 1.0
    ):
        raise ValueError(
            "Nth-to-default credit spread must be a decimal annual quote in [0, 1)."
        )
    normalized_notional = _nth_to_default_optional_number(notional, name="notional")
    if normalized_notional is not None and normalized_notional <= 0.0:
        raise ValueError("Nth-to-default notional must be positive.")
    normalized_recovery = _nth_to_default_optional_number(recovery, name="recovery")
    if normalized_recovery is not None and not 0.0 <= normalized_recovery < 1.0:
        raise ValueError("Nth-to-default recovery must lie in [0, 1).")
    normalized_correlation = _nth_to_default_optional_number(
        correlation,
        name="correlation",
    )
    if normalized_correlation is not None and not 0.0 <= normalized_correlation < 1.0:
        raise ValueError("Nth-to-default correlation must lie in [0, 1).")
    normalized_spread_risk_bump = _nth_to_default_optional_number(
        spread_risk_bump,
        name="spread_risk_bump",
    )
    if normalized_spread_risk_bump is None:
        normalized_spread_risk_bump = 1.0e-4
    if normalized_spread_risk_bump <= 0.0:
        raise ValueError("Nth-to-default spread_risk_bump must be positive.")

    strict_profile = str(contract_profile or "").strip()
    is_strict_p006 = strict_profile == _P006_NTH_TO_DEFAULT_CONTRACT_PROFILE
    authored_policy_terms = {
        "copula_family": copula_family,
        "settlement_rule": settlement_rule,
        "valuation_measure": valuation_measure,
        "marginal_credit_policy": marginal_credit_policy,
        "recovery_policy": recovery_policy,
        "correlation_policy": correlation_policy,
        "discounting_policy": discounting_policy,
        "spread_quote_convention": spread_quote_convention,
        "spread_to_hazard_mapping": spread_to_hazard_mapping,
        "premium_leg": premium_leg,
    }
    if is_strict_p006:
        required_authored_terms = {
            "reference_weights": reference_weights,
            "trigger_rank": trigger_rank,
            "notional": notional,
            "recovery": recovery,
            "correlation": correlation,
            "day_count": day_count,
            "currency": currency,
            "spread": credit_spread,
            "spread_risk_bump": spread_risk_bump,
            **authored_policy_terms,
        }
        missing = tuple(
            name
            for name, value in required_authored_terms.items()
            if value is None or value == ""
        )
        if missing:
            raise ValueError(
                "P006 nth-to-default semantic contract requires authored fields: "
                + ", ".join(missing)
            )

    normalized_day_count = _nth_to_default_day_count(day_count)
    normalized_currency = str(currency or "").strip().upper()
    default_policy_terms = {
        "copula_family": "gaussian",
        "settlement_rule": "terminal_if_rank_triggers_by_maturity",
        "valuation_measure": "terminal_protection_leg_pv",
        "marginal_credit_policy": "homogeneous_representative_curve_or_spread",
        "recovery_policy": "homogeneous_common",
        "correlation_policy": "gaussian_equicorrelation",
        "discounting_policy": "deterministic",
        "spread_quote_convention": "decimal_annual_representative_single_name",
        "spread_to_hazard_mapping": "credit_triangle_spread_over_one_minus_recovery",
        "premium_leg": "none",
    }
    normalized_policy_terms = {
        name: str(value if value is not None else default_policy_terms[name]).strip().lower()
        for name, value in authored_policy_terms.items()
    }
    if normalized_policy_terms["copula_family"] != "gaussian":
        raise ValueError("Nth-to-default semantic composition supports only a Gaussian copula.")
    if is_strict_p006:
        authored_string_terms = {
            "currency": currency,
            "day_count": day_count,
            **authored_policy_terms,
        }
        for name, expected in _P006_NTH_TO_DEFAULT_EXACT_AUTHORED_STRING_TERMS.items():
            value = authored_string_terms.get(name)
            if not isinstance(value, str) or value != expected:
                raise ValueError(
                    f"P006 nth-to-default {name} must be authored exactly as {expected!r}."
                )
        if reference_names != _P006_NTH_TO_DEFAULT_EXACT_NAMES:
            raise ValueError(
                "P006 nth-to-default reference_entities must be exactly "
                f"{_P006_NTH_TO_DEFAULT_EXACT_NAMES!r}."
            )
        if reference_weights is None or any(
            isinstance(weight, bool) or not isinstance(weight, Real)
            for weight in reference_weights
        ):
            raise ValueError(
                "P006 nth-to-default reference_weights must be authored finite numbers."
            )
        if normalized_weights != _P006_NTH_TO_DEFAULT_EXACT_WEIGHTS:
            raise ValueError(
                "P006 nth-to-default reference_weights must be exactly "
                f"{_P006_NTH_TO_DEFAULT_EXACT_WEIGHTS!r}."
            )
        if isinstance(trigger_rank, bool) or not isinstance(trigger_rank, int):
            raise ValueError("P006 nth-to-default trigger_rank must be the authored integer 2.")
        if trigger_rank != 2:
            raise ValueError("P006 nth-to-default trigger_rank must be exactly 2.")
        authored_numeric_terms = {
            "notional": notional,
            "spread": credit_spread,
            "recovery": recovery,
            "correlation": correlation,
            "spread_risk_bump": spread_risk_bump,
        }
        for name, value in authored_numeric_terms.items():
            if isinstance(value, bool) or not isinstance(value, Real):
                raise ValueError(
                    f"P006 nth-to-default {name} must be an authored finite number."
                )
        strict_values = {
            **normalized_policy_terms,
            "day_count": normalized_day_count,
            "currency": normalized_currency,
        }
        for name, expected in _P006_NTH_TO_DEFAULT_EXACT_TERMS.items():
            if strict_values.get(name) != expected:
                raise ValueError(f"P006 nth-to-default {name} must be {expected!r}.")
        normalized_numeric_terms = {
            "notional": normalized_notional,
            "spread": normalized_spread,
            "recovery": normalized_recovery,
            "correlation": normalized_correlation,
            "spread_risk_bump": normalized_spread_risk_bump,
        }
        for name, expected in _P006_NTH_TO_DEFAULT_EXACT_NUMERIC_TERMS.items():
            if not math.isclose(
                normalized_numeric_terms[name],
                expected,
                rel_tol=0.0,
                abs_tol=1.0e-15,
            ):
                raise ValueError(
                    f"P006 nth-to-default {name} must be exactly {expected!r}."
                )
    normalized_method = normalize_method(preferred_method)
    normalized_trigger_rank = max(int(trigger_rank), 1)
    if not schedule:
        raise ValueError("Nth-to-default contract requires a maturity or trigger schedule.")
    if is_strict_p006 and schedule != _P006_NTH_TO_DEFAULT_EXACT_OBSERVATION_SCHEDULE:
        raise ValueError(
            "P006 nth-to-default observation_schedule must be exactly "
            f"{_P006_NTH_TO_DEFAULT_EXACT_OBSERVATION_SCHEDULE!r}."
        )
    if len(reference_names) < 2:
        raise ValueError("Nth-to-default contract requires at least two reference entities.")
    if normalized_trigger_rank > len(reference_names):
        raise ValueError(
            "Nth-to-default trigger rank cannot exceed the number of reference entities."
        )
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "nth_to_default",
        preferred_method=preferred_method,
    )
    representative_credit_description = (
        "Selected representative credit curve retained for routing and provenance; "
        "the authored representative spread supersedes it for P006 marginal default probabilities."
        if is_strict_p006
        else "Portfolio credit curve used to derive marginal default probabilities."
    )

    product = SemanticProductSemantics(
        semantic_id="nth_to_default",
        semantic_version="c2.2",
        instrument_class="nth_to_default",
        instrument_aliases=("nth_to_default", "first_to_default", "basket_cds"),
        payoff_family="nth_to_default",
        conventions=ConventionEnv(
            day_count_convention=normalized_day_count,
            payment_currency=normalized_currency,
            reporting_currency=normalized_currency,
            tags=("terminal_protection_only",),
        ),
        timeline=_default_semantic_timeline(
            schedule,
            settlement_dates=schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="multi_asset_basket",
        payoff_rule="nth_default_name_weighted_loss_payment",
        settlement_rule=normalized_policy_terms["settlement_rule"],
        payoff_traits=(
            "credit_spread_dependence",
            "correlation_dependence",
            "default_contingent",
            "name_weighted_loss",
            "nth_default_trigger",
            "terminal_settlement",
        ),
        observables=(
            ObservableSpec(
                observable_id="basket_credit_curve",
                observable_type="credit_curve",
                description=representative_credit_description,
                source="credit_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="remaining_reference_pool",
                kind="contract_memory",
                description="Surviving reference-entity pool after each simulated default event.",
                source_observables=("basket_credit_curve",),
                tags=("pathwise_only", "remaining_pool", "schedule_state"),
            ),
            StateField(
                field_name="trigger_default_counter",
                kind="contract_memory",
                description="Running counter of realized defaults used to detect the nth trigger event.",
                source_observables=("basket_credit_curve",),
                tags=("pathwise_only", "schedule_state"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="nth_default_cash_settlement",
                settle_date_rule="settle_at_maturity_if_nth_default_occurs_by_maturity",
                amount_expression="total_notional_times_nth_defaulter_weight_times_loss_given_default",
                currency=normalized_currency,
                settlement_kind="cash",
                trigger="nth_default_before_maturity",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="identity",
            controller_role="none",
            decision_phase="decision",
            schedule_role="",
            admissible_actions=(),
            description="Nth-to-default semantics are automatic and have no strategic controller.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        term_fields=_freeze_mapping(
            {
                "contract_profile": strict_profile,
                "notional": normalized_notional,
                "basket_weights": normalized_weights,
                "spread": normalized_spread,
                "recovery": normalized_recovery,
                "correlation": normalized_correlation,
                "day_count": normalized_day_count,
                "currency": normalized_currency,
                **normalized_policy_terms,
                "spread_risk_bump": normalized_spread_risk_bump,
            }
        ),
        exercise_style="none",
        path_dependence="path_dependent",
        schedule_dependence=True,
        state_dependence="path_dependent",
        model_family="credit_copula",
        multi_asset=True,
        observation_schedule=schedule,
        observation_basis="maturity_horizon",
        selection_operator="nth_default_trigger",
        selection_scope="reference_entities",
        selection_count=normalized_trigger_rank,
        lock_rule="survivor_pool_updates_after_each_default",
        aggregation_rule="name_aligned_weight_times_loss_given_nth_default",
        maturity_settlement_rule=normalized_policy_terms["settlement_rule"],
        constituents=reference_names,
        state_variables=("remaining_reference_pool", "trigger_default_counter"),
        event_transitions=(
            "sample_correlated_default_times",
            "track_default_order",
            "settle_terminal_name_weight_if_rank_triggers",
        ),
        event_machine=_derive_event_machine(
            (
                "sample_correlated_default_times",
                "track_default_order",
                "settle_terminal_name_weight_if_rank_triggers",
            ),
            state_dependence="path_dependent",
        ),
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Discount curve used to present-value the nth-default settlement.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="credit_curve",
            description=representative_credit_description,
            capability="credit_curve",
            aliases=("hazard_curve", "survival_curve"),
            connector_hint="Provide the basket credit curve or reference-entity survival term structure.",
            allowed_provenance=("observed", "derived"),
        ),
    )

    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("nth_to_default_contract",),
        universal_checks=(
            "reference_entities_present",
            "trigger_rank_within_reference_pool",
            "maturity_or_trigger_schedule_present",
        ),
        semantic_checks=(
            "nth_default_order_explicit",
            "name_weight_alignment_explicit",
            "terminal_settlement_explicit",
            "copula_dependence_assumption_explicit",
            "spread_quote_and_1bp_risk_contract_explicit",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("first_to_default_basket",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_nth_to_default_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def make_credit_basket_tranche_contract(
    *,
    description: str,
    observation_schedule: tuple[str, ...] | list[str],
    reference_pool_size: int,
    attachment: float,
    detachment: float,
    preferred_method: str = "copula",
) -> SemanticContract:
    """Construct a tranche-style basket-credit semantic contract."""
    schedule = _normalize_schedule(observation_schedule)
    normalized_method = normalize_method(preferred_method)
    normalized_pool_size = max(int(reference_pool_size), 2)
    normalized_attachment = float(attachment)
    normalized_detachment = float(detachment)
    if not schedule:
        raise ValueError("Credit-basket tranche contract requires a maturity schedule.")
    if normalized_detachment <= normalized_attachment:
        raise ValueError("Tranche detachment must exceed attachment.")
    definition, surface, normalized_method = _resolve_registered_family_surface(
        "credit_basket_tranche",
        preferred_method=preferred_method,
    )

    reference_pool = tuple(f"REF{i + 1}" for i in range(normalized_pool_size))
    product = SemanticProductSemantics(
        semantic_id="credit_basket_tranche",
        semantic_version="c1.0",
        instrument_class="cdo",
        instrument_aliases=("cdo", "cdo_tranche", "synthetic_cdo", "tranche"),
        payoff_family="credit_basket_tranche",
        timeline=_default_semantic_timeline(
            schedule,
            settlement_dates=schedule,
            state_update_dates=schedule,
        ),
        underlier_structure="multi_asset_basket",
        payoff_rule="tranche_loss_payment",
        settlement_rule="settle_expected_tranche_loss_at_maturity",
        payoff_traits=(
            "credit_spread_dependence",
            "correlation_dependence",
            "default_contingent",
            "tranche_loss",
        ),
        observables=(
            ObservableSpec(
                observable_id="basket_credit_curve",
                observable_type="credit_curve",
                description="Representative credit curve used to derive marginal basket default probabilities.",
                source="credit_curve",
                schedule_role="observation_dates",
                availability_phase="observation",
            ),
        ),
        state_fields=(
            StateField(
                field_name="remaining_reference_pool",
                kind="contract_memory",
                description="Surviving reference-entity pool used by the copula loss model.",
                source_observables=("basket_credit_curve",),
                tags=("pathwise_only", "remaining_pool", "schedule_state"),
            ),
            StateField(
                field_name="cumulative_portfolio_loss_fraction",
                kind="contract_memory",
                description="Running portfolio loss fraction before tranche projection.",
                source_observables=("basket_credit_curve",),
                tags=("pathwise_only", "schedule_state"),
            ),
        ),
        obligations=(
            ObligationSpec(
                obligation_id="tranche_loss_cash_settlement",
                settle_date_rule="settle_expected_tranche_loss_at_maturity",
                amount_expression="discounted_expected_tranche_loss",
                settlement_kind="cash",
                trigger="maturity",
                provenance="semantic_contract",
            ),
        ),
        controller_protocol=ControllerProtocol(
            controller_style="identity",
            controller_role="none",
            decision_phase="decision",
            schedule_role="",
            admissible_actions=(),
            description="Tranche-loss semantics are automatic and have no strategic controller.",
        ),
        audit_info=_default_audit_info(),
        implementation_hints=_default_implementation_hints(
            event_machine_source="derived_from_event_transitions",
            primary_schedule_role="observation_dates",
        ),
        exercise_style="none",
        path_dependence="path_dependent",
        schedule_dependence=True,
        state_dependence="path_dependent",
        model_family="credit_copula",
        multi_asset=True,
        observation_schedule=schedule,
        observation_basis="maturity_horizon",
        selection_operator="tranche_loss_projection",
        selection_scope="reference_portfolio",
        selection_count=normalized_pool_size,
        lock_rule="survivor_pool_updates_after_each_default",
        aggregation_rule="expected_tranche_loss",
        maturity_settlement_rule="settle_expected_tranche_loss_at_maturity",
        constituents=reference_pool,
        state_variables=("remaining_reference_pool", "cumulative_portfolio_loss_fraction"),
        event_transitions=(
            "sample_correlated_default_times",
            "accumulate_portfolio_loss",
            "project_tranche_loss_at_maturity",
        ),
        event_machine=_derive_event_machine(
            (
                "sample_correlated_default_times",
                "accumulate_portfolio_loss",
                "project_tranche_loss_at_maturity",
            ),
            state_dependence="path_dependent",
        ),
        term_fields={
            "reference_pool_size": normalized_pool_size,
            "attachment": normalized_attachment,
            "detachment": normalized_detachment,
        },
    )

    required_inputs = (
        SemanticMarketInputSpec(
            input_id="discount_curve",
            description="Discount curve used to present-value tranche loss.",
            capability="discount_curve",
            aliases=("discount", "discount_rate"),
            connector_hint="Use the settlement discount curve.",
            allowed_provenance=("observed",),
        ),
        SemanticMarketInputSpec(
            input_id="credit_curve",
            description="Representative basket credit curve used for marginal default probabilities.",
            capability="credit_curve",
            aliases=("hazard_curve", "survival_curve"),
            connector_hint="Provide the basket credit curve or representative hazard term structure.",
            allowed_provenance=("observed", "derived"),
        ),
    )

    return _semantic_contract_from_sections(
        product=product,
        required_inputs=required_inputs,
        candidate_methods=definition.candidate_methods,
        preferred_method=normalized_method,
        bundle_hints=("credit_basket_tranche_contract",),
        universal_checks=(
            "reference_pool_size_present",
            "tranche_bounds_valid",
            "maturity_schedule_present",
        ),
        semantic_checks=(
            "tranche_attachment_detachment_explicit",
            "copula_dependence_assumption_explicit",
        ),
        comparison_targets=(normalized_method,),
        reduction_cases=("mezzanine_tranche",),
        target_modules=surface.target_modules,
        primitive_families=surface.primitive_families,
        adapter_obligations=surface.adapter_obligations,
        proving_tasks=(
            "compile_request_to_product_ir",
            "validate_credit_basket_tranche_contract",
            "emit_bounded_semantic_blueprint",
        ),
        spec_schema_hints=surface.spec_schema_hints,
        description=description,
    )


def _contract_requires_input(contract: SemanticContract, input_id: str) -> bool:
    """Return whether the semantic contract requires one named market input."""
    return any(
        str(spec.input_id).strip() == input_id
        for spec in getattr(contract.market_data, "required_inputs", ())
    )


def _rebuild_ranked_observation_basket_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a ranked-observation basket contract for one preferred method."""
    product = contract.product
    return make_ranked_observation_basket_contract(
        description=contract.description,
        constituents=tuple(getattr(product, "constituents", ()) or ()),
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        include_correlation=_contract_requires_input(contract, "correlation_matrix"),
    )


def _rebuild_terminal_basket_option_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a bounded terminal-basket contract for one method surface."""
    product = contract.product
    terms = dict(getattr(product, "term_fields", {}) or {})
    return make_terminal_basket_option_contract(
        description=contract.description,
        constituents=tuple(getattr(product, "constituents", ()) or ()),
        expiry_date=tuple(getattr(product, "observation_schedule", ()) or ())[0],
        notional=float(terms["notional"]),
        spots=tuple(terms["spots"]),
        volatilities=tuple(terms["volatilities"]),
        dividend_yields=tuple(terms["dividend_yields"]),
        strike=float(terms["strike"]),
        correlation=tuple(tuple(row) for row in terms["correlation"]),
        day_count=str(terms["day_count"]),
        n_paths=int(terms["n_paths"]),
        n_steps=int(terms["n_steps"]),
        seed=int(terms["seed"]),
        mc_method=str(terms["mc_method"]),
        contract_profile=str(terms["contract_profile"]),
        preferred_method=normalized_method,
    )


def _rebuild_vanilla_option_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a vanilla option contract for one preferred method."""
    product = contract.product
    rebuilt = make_vanilla_option_contract(
        description=contract.description,
        underliers=tuple(getattr(product, "constituents", ()) or ()),
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        underlying_asset_class=getattr(getattr(product, "underlying", None), "asset_class", ""),
        option_type=str(getattr(product, "option_type", "") or ""),
    )
    model_family = str(getattr(product, "model_family", "") or "").strip()
    if model_family not in {"", "generic", "equity_diffusion"}:
        rebuilt_product = dataclasses.replace(
            rebuilt.product,
            model_family=model_family,
            payoff_traits=tuple(getattr(product, "payoff_traits", ()) or ()),
        )
        primitive_families = tuple(
            getattr(getattr(contract, "blueprint", None), "primitive_families", ()) or ()
        )
        if primitive_families:
            rebuilt_blueprint = dataclasses.replace(
                rebuilt.blueprint,
                primitive_families=primitive_families,
            )
        else:
            rebuilt_blueprint = rebuilt.blueprint
        return dataclasses.replace(
            rebuilt,
            product=rebuilt_product,
            blueprint=rebuilt_blueprint,
        )
    return rebuilt


def _rebuild_lookback_option_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Specialize a lookback method surface without rebuilding its economics."""
    definition, surface, resolved_method = _resolve_registered_family_surface(
        "lookback_option",
        preferred_method=normalized_method,
        exercise_style=contract.product.exercise_style,
    )
    return dataclasses.replace(
        contract,
        methods=dataclasses.replace(
            contract.methods,
            candidate_methods=definition.candidate_methods,
            reference_methods=(resolved_method,),
            production_methods=(resolved_method,),
            preferred_method=resolved_method,
        ),
        validation=dataclasses.replace(
            contract.validation,
            comparison_targets=(resolved_method,),
        ),
        blueprint=dataclasses.replace(
            contract.blueprint,
            target_modules=surface.target_modules,
            primitive_families=surface.primitive_families,
            adapter_obligations=surface.adapter_obligations,
            spec_schema_hints=surface.spec_schema_hints,
        ),
    )


def _rebuild_american_option_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild an early-exercise option contract for one preferred method."""
    product = contract.product
    return make_american_option_contract(
        description=contract.description,
        underliers=tuple(getattr(product, "constituents", ()) or ()),
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        exercise_style=str(getattr(product, "exercise_style", "american") or "american"),
        underlying_asset_class=getattr(getattr(product, "underlying", None), "asset_class", ""),
        option_type=str(getattr(product, "option_type", "") or ""),
    )


def _rebuild_quanto_option_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a quanto option contract for one preferred method."""
    product = contract.product
    term_fields = dict(getattr(product, "term_fields", {}) or {})
    return make_quanto_option_contract(
        description=contract.description,
        underliers=tuple(getattr(product, "constituents", ()) or ()),
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        underlying_asset_class=getattr(getattr(product, "underlying", None), "asset_class", ""),
        option_type=str(getattr(product, "option_type", "") or ""),
        underlier_currency=term_fields.get("underlier_currency"),
        domestic_currency=term_fields.get("domestic_currency"),
        fx_pair=term_fields.get("fx_pair"),
        underlier_vol_surface_key=term_fields.get("underlier_vol_surface_key"),
        fx_vol_surface_key=term_fields.get("fx_vol_surface_key"),
        quanto_correlation_key=term_fields.get("quanto_correlation_key"),
    )


def _rebuild_callable_bond_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a callable-bond contract for one preferred method."""
    product = contract.product
    return make_callable_bond_contract(
        description=contract.description,
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        term_fields=dict(getattr(product, "term_fields", {}) or {}),
    )


def _rebuild_range_accrual_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a range-accrual contract for one preferred method."""
    product = contract.product
    term_fields = dict(getattr(product, "term_fields", {}) or {})
    return make_range_accrual_contract(
        description=contract.description,
        reference_index=str(term_fields.get("reference_index") or ""),
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        coupon_definition=term_fields.get("coupon_definition"),
        range_condition=term_fields.get("range_condition"),
        settlement_profile=term_fields.get("settlement_profile"),
        callability=term_fields.get("callability"),
        dynamic_features=term_fields.get("dynamic_features"),
        preferred_method=normalized_method,
    )


def _rebuild_rate_style_swaption_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a rate-style swaption contract for one preferred method."""
    product = contract.product
    return make_rate_style_swaption_contract(
        description=contract.description,
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        exercise_style=str(getattr(product, "exercise_style", "european") or "european"),
        term_fields=dict(getattr(product, "term_fields", {}) or {}),
    )


def _rebuild_physical_bermudan_swaption_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild the strict physical Bermudan contract without deriving terms."""
    product = contract.product
    terms = dict(getattr(product, "term_fields", {}) or {})
    return make_physical_bermudan_swaption_contract(
        description=contract.description,
        preferred_method=normalized_method,
        **terms,
    )


def _rebuild_period_rate_option_strip_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a period rate-option strip contract for one preferred method."""
    product = contract.product
    return make_period_rate_option_strip_contract(
        description=contract.description,
        instrument_class=str(getattr(product, "instrument_class", "") or "cap"),
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        term_fields=dict(product.term_fields),
    )


def _rebuild_credit_default_swap_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a single-name CDS contract for one preferred method."""
    product = contract.product
    return make_credit_default_swap_contract(
        description=contract.description,
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        preferred_method=normalized_method,
        reference_entities=tuple(getattr(product, "constituents", ()) or ()),
    )


def _rebuild_nth_to_default_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild an nth-to-default contract for one preferred method."""
    product = contract.product
    term_fields = dict(getattr(product, "term_fields", {}) or {})
    contract_profile = str(term_fields.get("contract_profile") or "")
    day_count = term_fields.get("day_count")
    if (
        contract_profile == _P006_NTH_TO_DEFAULT_CONTRACT_PROFILE
        and day_count == "ACT_360"
    ):
        day_count = "ACT/360"
    return make_nth_to_default_contract(
        description=contract.description,
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        reference_entities=tuple(getattr(product, "constituents", ()) or ()),
        reference_weights=tuple(term_fields.get("basket_weights") or ()) or None,
        trigger_rank=max(int(getattr(product, "selection_count", 1) or 1), 1),
        credit_spread=term_fields.get("spread"),
        notional=term_fields.get("notional"),
        recovery=term_fields.get("recovery"),
        correlation=term_fields.get("correlation"),
        day_count=day_count,
        currency=term_fields.get("currency", ""),
        copula_family=term_fields.get("copula_family"),
        settlement_rule=term_fields.get("settlement_rule"),
        valuation_measure=term_fields.get("valuation_measure"),
        marginal_credit_policy=term_fields.get("marginal_credit_policy"),
        recovery_policy=term_fields.get("recovery_policy"),
        correlation_policy=term_fields.get("correlation_policy"),
        discounting_policy=term_fields.get("discounting_policy"),
        spread_quote_convention=term_fields.get("spread_quote_convention"),
        spread_to_hazard_mapping=term_fields.get("spread_to_hazard_mapping"),
        premium_leg=term_fields.get("premium_leg"),
        spread_risk_bump=term_fields.get("spread_risk_bump"),
        contract_profile=contract_profile,
        preferred_method=normalized_method,
    )


def _rebuild_credit_basket_tranche_contract(
    contract: SemanticContract,
    normalized_method: str,
) -> SemanticContract:
    """Rebuild a credit-basket tranche contract for one preferred method."""
    product = contract.product
    term_fields = dict(getattr(product, "term_fields", {}) or {})
    reference_pool_size = int(
        term_fields.get("reference_pool_size")
        or len(tuple(getattr(product, "constituents", ()) or ()))
        or 2
    )
    return make_credit_basket_tranche_contract(
        description=contract.description,
        observation_schedule=tuple(getattr(product, "observation_schedule", ()) or ()),
        reference_pool_size=reference_pool_size,
        attachment=float(term_fields.get("attachment") or 0.0),
        detachment=float(term_fields.get("detachment") or 1.0),
        preferred_method=normalized_method,
    )


_SEMANTIC_CONTRACT_REBUILDERS: Mapping[str, Callable[[SemanticContract, str], SemanticContract]] = MappingProxyType(
    {
        "terminal_basket_option": _rebuild_terminal_basket_option_contract,
        "ranked_observation_basket": _rebuild_ranked_observation_basket_contract,
        "vanilla_option": _rebuild_vanilla_option_contract,
        "lookback_option": _rebuild_lookback_option_contract,
        "american_option": _rebuild_american_option_contract,
        "quanto_option": _rebuild_quanto_option_contract,
        "callable_bond": _rebuild_callable_bond_contract,
        "range_accrual": _rebuild_range_accrual_contract,
        "rate_style_swaption": _rebuild_rate_style_swaption_contract,
        "physical_bermudan_swaption": _rebuild_physical_bermudan_swaption_contract,
        "period_rate_option_strip": _rebuild_period_rate_option_strip_contract,
        "credit_default_swap": _rebuild_credit_default_swap_contract,
        "nth_to_default": _rebuild_nth_to_default_contract,
        "credit_basket_tranche": _rebuild_credit_basket_tranche_contract,
    }
)


def validate_semantic_family_registry() -> None:
    """Raise when the semantic family/method registry is internally inconsistent."""
    errors: list[str] = []
    semantic_ids_with_rebuilders = set(_SEMANTIC_CONTRACT_REBUILDERS.keys())
    family_semantic_ids = {definition.semantic_id for definition in _SEMANTIC_FAMILY_REGISTRY.values()}

    for family_key, definition in _SEMANTIC_FAMILY_REGISTRY.items():
        candidate_methods = tuple(definition.candidate_methods)
        surface_methods = tuple(definition.method_surfaces.keys())
        if not candidate_methods:
            errors.append(f"{family_key}: candidate_methods cannot be empty")
        if surface_methods != candidate_methods:
            errors.append(
                f"{family_key}: method surfaces {surface_methods} do not exactly match candidate methods {candidate_methods}"
            )
        if definition.default_preferred_method and definition.default_preferred_method not in candidate_methods:
            errors.append(
                f"{family_key}: default method `{definition.default_preferred_method}` is not in candidate methods {candidate_methods}"
            )
        for method_name, surface in definition.method_surfaces.items():
            if surface.method != method_name:
                errors.append(
                    f"{family_key}: surface key `{method_name}` does not match surface.method `{surface.method}`"
                )
            if not surface.target_modules:
                errors.append(f"{family_key}:{method_name}: target_modules cannot be empty")
            if not surface.spec_schema_hints:
                errors.append(f"{family_key}:{method_name}: spec_schema_hints cannot be empty")

    missing_rebuilders = sorted(family_semantic_ids - semantic_ids_with_rebuilders)
    if missing_rebuilders:
        errors.append(
            f"semantic families missing rebuilders: {tuple(missing_rebuilders)}"
        )

    extra_rebuilders = sorted(semantic_ids_with_rebuilders - family_semantic_ids)
    if extra_rebuilders:
        errors.append(
            f"rebuilders registered for unknown semantic families: {tuple(extra_rebuilders)}"
        )

    if errors:
        raise ValueError("Invalid semantic family registry: " + "; ".join(errors))


def specialize_semantic_contract_for_method(
    semantic_contract: SemanticContract | None,
    *,
    preferred_method: str | None,
) -> SemanticContract | None:
    """Return the method-specialized contract using the shared registry-backed authority."""
    if semantic_contract is None or not preferred_method:
        return semantic_contract
    normalized_method = normalize_method(preferred_method)
    current_method = normalize_method(getattr(semantic_contract.methods, "preferred_method", "") or "")
    semantic_id = str(getattr(semantic_contract, "semantic_id", "") or "").strip()
    rebuilder = _SEMANTIC_CONTRACT_REBUILDERS.get(semantic_id)
    if rebuilder is None:
        return semantic_contract
    if current_method == normalized_method:
        try:
            surface = resolve_semantic_method_surface(
                semantic_id,
                normalized_method,
                exercise_style=getattr(semantic_contract.product, "exercise_style", None),
            )
        except ValueError:
            surface = None
        if surface is not None:
            blueprint = getattr(semantic_contract, "blueprint", None)
            if blueprint is not None and (
                tuple(getattr(blueprint, "target_modules", ()) or ()) == surface.target_modules
                and tuple(getattr(blueprint, "primitive_families", ()) or ()) == surface.primitive_families
                and tuple(getattr(blueprint, "adapter_obligations", ()) or ()) == surface.adapter_obligations
                and tuple(getattr(blueprint, "spec_schema_hints", ()) or ()) == surface.spec_schema_hints
            ):
                return semantic_contract
    return rebuilder(semantic_contract, normalized_method)


validate_semantic_family_registry()


def draft_semantic_contract(
    description: str,
    instrument_type: str | None = None,
    *,
    term_sheet=None,
) -> SemanticContract | None:
    """Draft the canonical semantic contract from a natural-language request."""
    text = _combined_request_text(description, instrument_type, term_sheet)
    return _draft_shape_contract(text, description, instrument_type, term_sheet)


def _parse_market_input_spec(payload: SemanticMarketInputSpec | dict[str, Any]) -> SemanticMarketInputSpec:
    """Normalize one market-input record."""
    if isinstance(payload, SemanticMarketInputSpec):
        return payload
    capability = payload.get("capability")
    normalized_capability = None
    if capability is not None and str(capability).strip():
        normalized_capability = normalize_capability_name(str(capability))
    return SemanticMarketInputSpec(
        input_id=str(payload["input_id"]).strip(),
        description=str(payload.get("description", "")).strip(),
        capability=normalized_capability,
        aliases=_tuple(payload.get("aliases", ())),
        connector_hint=str(payload.get("connector_hint", "")).strip(),
        derivable_from=_tuple(payload.get("derivable_from", ())),
        allowed_provenance=_tuple(payload.get("allowed_provenance", ("observed",))),
    )


def _parse_underlying_axes(
    payload: SemanticUnderlyingAxes | dict[str, Any] | None,
) -> SemanticUnderlyingAxes:
    """Normalize canonical underlier-axis metadata."""
    if isinstance(payload, SemanticUnderlyingAxes):
        return payload
    if not payload:
        return SemanticUnderlyingAxes()
    return SemanticUnderlyingAxes(
        asset_class=str(payload.get("asset_class", "")).strip().lower(),
        identifiers=_tuple(payload.get("identifiers", ())),
    )


def _parse_product_semantics(
    payload: SemanticProductSemantics | dict[str, Any],
) -> SemanticProductSemantics:
    """Normalize product semantics."""
    if isinstance(payload, SemanticProductSemantics):
        return payload
    semantic_id = str(payload["semantic_id"]).strip()
    instrument_class = str(payload.get("instrument_class", semantic_id)).strip()
    event_transitions = _tuple(payload.get("event_transitions", ()))
    state_dependence = str(payload.get("state_dependence", "terminal_markov")).strip()
    observation_schedule = _tuple(payload.get("observation_schedule", ()))
    return SemanticProductSemantics(
        semantic_id=semantic_id,
        semantic_version=str(payload.get("semantic_version", "c2.0")).strip(),
        instrument_class=instrument_class,
        instrument_aliases=_tuple(payload.get("instrument_aliases", ())),
        payoff_family=str(payload["payoff_family"]).strip(),
        derivative_family=str(payload.get("derivative_family", "")).strip().lower(),
        underlying=_parse_underlying_axes(payload.get("underlying")),
        option_type=str(payload.get("option_type", "")).strip().lower(),
        conventions=_parse_convention_env(payload.get("conventions", {})),
        timeline=_parse_semantic_timeline(
            payload.get("timeline", {}),
            fallback_schedule=observation_schedule,
            includes_decision=str(payload.get("exercise_style", "none")).strip() != "none",
        ),
        underlier_structure=str(payload.get("underlier_structure", "")).strip(),
        payoff_rule=str(payload.get("payoff_rule", "")).strip(),
        settlement_rule=str(payload.get("settlement_rule", "")).strip(),
        payoff_traits=_tuple(payload.get("payoff_traits", ())),
        observables=tuple(
            _parse_observable_spec(item)
            for item in payload.get("observables", ())
        ),
        state_fields=tuple(
            _parse_state_field(item)
            for item in payload.get("state_fields", ())
        ) or _legacy_state_fields(payload.get("state_variables", ())),
        obligations=tuple(
            _parse_obligation_spec(item)
            for item in payload.get("obligations", ())
        ),
        controller_protocol=_parse_controller_protocol(payload.get("controller_protocol", {})),
        audit_info=_parse_audit_info(payload.get("audit_info", {})),
        implementation_hints=_parse_implementation_hints(payload.get("implementation_hints", {})),
        term_fields=_freeze_mapping(payload.get("term_fields")),
        exercise_style=str(payload.get("exercise_style", "none")).strip(),
        path_dependence=str(payload.get("path_dependence", "terminal_markov")).strip(),
        schedule_dependence=bool(payload.get("schedule_dependence", False)),
        state_dependence=state_dependence,
        model_family=str(payload.get("model_family", "generic")).strip(),
        multi_asset=bool(payload.get("multi_asset", False)),
        observation_schedule=observation_schedule,
        observation_basis=str(payload.get("observation_basis", "")).strip(),
        selection_operator=str(payload.get("selection_operator", "")).strip(),
        selection_scope=str(payload.get("selection_scope", "")).strip(),
        selection_count=int(payload.get("selection_count", 0)),
        lock_rule=str(payload.get("lock_rule", "")).strip(),
        aggregation_rule=str(payload.get("aggregation_rule", "")).strip(),
        maturity_settlement_rule=str(payload.get("maturity_settlement_rule", "")).strip(),
        constituents=_tuple(payload.get("constituents", ())),
        state_variables=_tuple(payload.get("state_variables", ())),
        event_transitions=event_transitions,
        event_machine=_derive_event_machine(
            event_transitions,
            state_dependence=state_dependence,
            explicit_machine=payload.get("event_machine"),
        ),
    )


def _parse_market_data_contract(
    payload: SemanticMarketDataContract | dict[str, Any],
) -> SemanticMarketDataContract:
    """Normalize market-data contract fields."""
    if isinstance(payload, SemanticMarketDataContract):
        return payload
    return SemanticMarketDataContract(
        required_inputs=tuple(
            _parse_market_input_spec(item)
            for item in payload.get("required_inputs", ())
        ),
        optional_inputs=tuple(
            _parse_market_input_spec(item)
            for item in payload.get("optional_inputs", ())
        ),
        derivable_inputs=_tuple(payload.get("derivable_inputs", ())),
        estimation_policy=_tuple(payload.get("estimation_policy", ())),
        provenance_requirements=_tuple(payload.get("provenance_requirements", ())),
        missing_data_error_policy=_tuple(payload.get("missing_data_error_policy", ())),
    )


def _normalize_methods(values) -> tuple[str, ...]:
    """Normalize method labels while preserving order."""
    normalized: list[str] = []
    for value in values or ():
        method = normalize_method(str(value))
        if method and method not in normalized:
            normalized.append(method)
    return tuple(normalized)


def _parse_method_contract(
    payload: SemanticMethodContract | dict[str, Any],
) -> SemanticMethodContract:
    """Normalize method contract fields."""
    if isinstance(payload, SemanticMethodContract):
        return payload
    preferred = payload.get("preferred_method")
    return SemanticMethodContract(
        candidate_methods=_normalize_methods(payload.get("candidate_methods", ())),
        reference_methods=_normalize_methods(payload.get("reference_methods", ())),
        production_methods=_normalize_methods(payload.get("production_methods", ())),
        unsupported_variants=_tuple(payload.get("unsupported_variants", ())),
        method_limitations=_tuple(payload.get("method_limitations", ())),
        preferred_method=normalize_method(str(preferred)) if preferred else None,
    )


def _parse_validation_contract(
    payload: SemanticValidationContract | dict[str, Any],
) -> SemanticValidationContract:
    """Normalize validation fields."""
    if isinstance(payload, SemanticValidationContract):
        return payload
    return SemanticValidationContract(
        bundle_hints=_tuple(payload.get("bundle_hints", ())),
        universal_checks=_tuple(payload.get("universal_checks", ())),
        semantic_checks=_tuple(payload.get("semantic_checks", ())),
        comparison_targets=_tuple(payload.get("comparison_targets", ())),
        reduction_cases=_tuple(payload.get("reduction_cases", ())),
    )


def _parse_blueprint_hints(
    payload: SemanticBlueprintHints | dict[str, Any],
) -> SemanticBlueprintHints:
    """Normalize blueprint hint fields."""
    if isinstance(payload, SemanticBlueprintHints):
        return payload
    return SemanticBlueprintHints(
        target_modules=_tuple(payload.get("target_modules", ())),
        primitive_families=_tuple(payload.get("primitive_families", ())),
        adapter_obligations=_tuple(payload.get("adapter_obligations", ())),
        proving_tasks=_tuple(payload.get("proving_tasks", ())),
        blocked_by=_tuple(payload.get("blocked_by", ())),
        spec_schema_hints=_tuple(payload.get("spec_schema_hints", ())),
    )


def _parse_convention_env(payload: ConventionEnv | dict[str, Any] | None) -> ConventionEnv:
    """Normalize the compact convention environment."""
    if isinstance(payload, ConventionEnv):
        return payload
    payload = dict(payload or {})
    return ConventionEnv(
        calendar=str(payload.get("calendar", "")).strip(),
        business_day_convention=str(payload.get("business_day_convention", "")).strip(),
        day_count_convention=str(payload.get("day_count_convention", "")).strip(),
        settlement_lag=str(payload.get("settlement_lag", "")).strip(),
        payment_currency=str(payload.get("payment_currency", "")).strip(),
        reporting_currency=str(payload.get("reporting_currency", "")).strip(),
        tags=_tuple(payload.get("tags", ())),
    )


def _parse_semantic_timeline(
    payload: SemanticTimeline | dict[str, Any] | None,
    *,
    fallback_schedule: tuple[str, ...] = (),
    includes_decision: bool = False,
) -> SemanticTimeline:
    """Normalize phase-aware timeline metadata."""
    if isinstance(payload, SemanticTimeline):
        return payload
    payload = dict(payload or {})
    if not payload:
        return _default_semantic_timeline(
            fallback_schedule,
            includes_decision=includes_decision,
            settlement_dates=fallback_schedule[-1:] if fallback_schedule else (),
        )
    return SemanticTimeline(
        phase_order=_normalize_phase_order(payload.get("phase_order", DEFAULT_PHASE_ORDER)),
        anchor_dates=_normalize_schedule(payload.get("anchor_dates", fallback_schedule)),
        event_dates=_normalize_schedule(payload.get("event_dates", fallback_schedule)),
        observation_dates=_normalize_schedule(payload.get("observation_dates", fallback_schedule)),
        decision_dates=_normalize_schedule(payload.get("decision_dates", fallback_schedule if includes_decision else ())),
        determination_dates=_normalize_schedule(payload.get("determination_dates", fallback_schedule)),
        settlement_dates=_normalize_schedule(payload.get("settlement_dates", fallback_schedule[-1:] if fallback_schedule else ())),
        state_update_dates=_normalize_schedule(payload.get("state_update_dates", fallback_schedule)),
    )


def _parse_observable_spec(payload: ObservableSpec | dict[str, Any]) -> ObservableSpec:
    """Normalize one observable spec."""
    if isinstance(payload, ObservableSpec):
        return payload
    return ObservableSpec(
        observable_id=str(payload["observable_id"]).strip(),
        observable_type=str(payload["observable_type"]).strip(),
        description=str(payload.get("description", "")).strip(),
        source=str(payload.get("source", "")).strip(),
        schedule_role=str(payload.get("schedule_role", "")).strip(),
        availability_phase=str(payload.get("availability_phase", "observation")).strip().lower(),
        dependencies=_tuple(payload.get("dependencies", ())),
    )


def _parse_state_field(payload: StateField | dict[str, Any]) -> StateField:
    """Normalize one state-field record."""
    if isinstance(payload, StateField):
        return payload
    return StateField(
        field_name=str(payload["field_name"]).strip(),
        kind=str(payload.get("kind", "contract_memory")).strip(),
        description=str(payload.get("description", "")).strip(),
        source_observables=_tuple(payload.get("source_observables", ())),
        tags=_tuple(payload.get("tags", ())),
    )


def _parse_obligation_spec(payload: ObligationSpec | dict[str, Any]) -> ObligationSpec:
    """Normalize one obligation spec."""
    if isinstance(payload, ObligationSpec):
        return payload
    return ObligationSpec(
        obligation_id=str(payload["obligation_id"]).strip(),
        settle_date_rule=str(payload.get("settle_date_rule", "")).strip(),
        amount_expression=str(payload.get("amount_expression", "")).strip(),
        currency=str(payload.get("currency", "")).strip(),
        settlement_kind=str(payload.get("settlement_kind", "cash")).strip(),
        trigger=str(payload.get("trigger", "")).strip(),
        provenance=str(payload.get("provenance", "")).strip(),
    )


def _parse_controller_protocol(
    payload: ControllerProtocol | dict[str, Any] | None,
) -> ControllerProtocol:
    """Normalize controller protocol metadata."""
    if isinstance(payload, ControllerProtocol):
        return payload
    payload = dict(payload or {})
    return ControllerProtocol(
        controller_style=str(payload.get("controller_style", "identity")).strip(),
        controller_role=str(payload.get("controller_role", "none")).strip(),
        decision_phase=str(payload.get("decision_phase", "decision")).strip().lower(),
        schedule_role=str(payload.get("schedule_role", "")).strip(),
        admissible_actions=_tuple(payload.get("admissible_actions", ())),
        description=str(payload.get("description", "")).strip(),
    )


def _parse_audit_info(payload: SemanticAuditInfo | dict[str, Any] | None) -> SemanticAuditInfo:
    """Normalize semantic audit metadata."""
    if isinstance(payload, SemanticAuditInfo):
        return payload
    payload = dict(payload or {})
    return SemanticAuditInfo(
        semantic_origin=str(payload.get("semantic_origin", "")).strip(),
        provenance=_tuple(payload.get("provenance", ())),
        notes=_tuple(payload.get("notes", ())),
        legacy_mirrors=_tuple(payload.get("legacy_mirrors", ())),
    )


def _parse_implementation_hints(
    payload: ImplementationHints | dict[str, Any] | None,
) -> ImplementationHints:
    """Normalize implementation-hint metadata."""
    if isinstance(payload, ImplementationHints):
        return payload
    payload = dict(payload or {})
    return ImplementationHints(
        preserve_route_behavior=bool(payload.get("preserve_route_behavior", True)),
        event_machine_source=str(payload.get("event_machine_source", "")).strip(),
        primary_schedule_role=str(payload.get("primary_schedule_role", "")).strip(),
        notes=_tuple(payload.get("notes", ())),
    )


def _normalize_schedule(values) -> tuple[str, ...]:
    """Normalize observation schedule values to ISO-date strings."""
    normalized: list[str] = []
    for value in values or ():
        if value is None:
            continue
        if isinstance(value, date):
            text = value.isoformat()
        else:
            text = str(value).strip()
        if text and text not in normalized:
            normalized.append(text)
    return tuple(normalized)


def _normalize_phase_order(values) -> tuple[str, ...]:
    """Normalize phase-order metadata."""
    normalized: list[str] = []
    for value in values or DEFAULT_PHASE_ORDER:
        text = str(value).strip().lower()
        if text and text not in normalized:
            normalized.append(text)
    return tuple(normalized) or DEFAULT_PHASE_ORDER


def _default_semantic_timeline(
    schedule: tuple[str, ...] | list[str],
    *,
    includes_decision: bool = False,
    settlement_dates: tuple[str, ...] | list[str] | None = None,
    state_update_dates: tuple[str, ...] | list[str] = (),
) -> SemanticTimeline:
    """Default omitted settlement to maturity; preserve explicitly empty dates."""
    normalized_schedule = _normalize_schedule(schedule)
    normalized_settlement = _normalize_schedule(
        normalized_schedule[-1:] if settlement_dates is None else settlement_dates
    ) if normalized_schedule else ()
    normalized_state_updates = _normalize_schedule(state_update_dates)
    return SemanticTimeline(
        phase_order=DEFAULT_PHASE_ORDER,
        anchor_dates=normalized_schedule,
        event_dates=normalized_schedule,
        observation_dates=normalized_schedule,
        decision_dates=normalized_schedule if includes_decision else (),
        determination_dates=normalized_schedule,
        settlement_dates=normalized_settlement,
        state_update_dates=normalized_state_updates,
    )


def _legacy_state_fields(values) -> tuple[StateField, ...]:
    """Derive typed state fields from legacy state_variables."""
    fields: list[StateField] = []
    for name in _tuple(values):
        lower = name.lower()
        if any(token in lower for token in ("spot", "price", "rate")):
            kind = "event_state"
            tags = ("recombining_safe",)
        else:
            kind = "contract_memory"
            tags = ("schedule_state",) if "schedule" in lower else ()
        fields.append(
            StateField(
                field_name=name,
                kind=kind,
                description=f"Legacy-derived typed state field for `{name}`.",
                source_observables=(),
                tags=tags,
            )
        )
    return tuple(fields)


def _parse_explicit_event_machine(payload: object) -> object:
    """Hydrate an explicit machine without deriving or discarding authored fields."""
    from trellis.agent.event_machine import (
        EventAction,
        EventGuard,
        EventMachine,
        EventState,
        EventTransition,
    )

    sequence_fields = {
        EventMachine: {"states": EventState, "transitions": EventTransition, "terminal_states": str},
        EventState: {"state_variables": str},
        EventGuard: {"parameters": str},
        EventAction: {"parameters": str},
    }
    optional_records = {"guard": EventGuard, "action": EventAction}

    def parse_record(value, record_type):
        if isinstance(value, record_type):
            return value
        if not isinstance(value, Mapping):
            raise TypeError(f"{record_type.__name__} must be a typed record or mapping")
        fields = dict(value)
        for name, item in fields.items():
            item_type = sequence_fields.get(record_type, {}).get(name)
            if item_type is not None:
                if not isinstance(item, (tuple, list)):
                    raise TypeError(f"{record_type.__name__}.{name} must be a list or tuple")
                if item_type is str:
                    if not all(isinstance(entry, str) for entry in item):
                        raise TypeError(f"{record_type.__name__}.{name} must contain strings")
                    fields[name] = tuple(item)
                else:
                    fields[name] = tuple(parse_record(entry, item_type) for entry in item)
            elif record_type is EventTransition and name in optional_records:
                fields[name] = None if item is None else parse_record(item, optional_records[name])
            elif record_type is EventTransition and name == "priority":
                if type(item) is not int:
                    raise TypeError("EventTransition.priority must be an integer")
            elif not isinstance(item, str):
                raise TypeError(f"{record_type.__name__}.{name} must be a string")
        # Constructors reject unknown fields and missing required fields; an
        # explicit malformed machine must never fall back to derived semantics.
        return record_type(**fields)

    return parse_record(payload, EventMachine)


def _derive_event_machine(
    event_transitions: tuple[str, ...] | list[str],
    *,
    state_dependence: str,
    explicit_machine: object | None = None,
) -> object | None:
    """Derive a typed event machine from legacy transitions when needed."""
    if explicit_machine is not None:
        return _parse_explicit_event_machine(explicit_machine)
    transitions = _tuple(event_transitions)
    if not transitions:
        return None
    try:
        from trellis.agent.event_machine import event_transitions_to_machine
        return event_transitions_to_machine(
            transitions,
            state_dependence=state_dependence,
        )
    except Exception:
        return None


def _default_audit_info() -> SemanticAuditInfo:
    """Return the default semantic audit info for checked-in factories."""
    return SemanticAuditInfo(
        semantic_origin="checked_in_factory",
        provenance=("checked_in_factory", "deterministic_semantic_contract"),
        notes=("legacy semantic string fields are retained as mirrors in tranche 1",),
        legacy_mirrors=("settlement_rule", "event_transitions", "state_variables"),
    )


def _default_implementation_hints(
    *,
    event_machine_source: str,
    primary_schedule_role: str,
) -> ImplementationHints:
    """Return default implementation hints for checked-in semantic factories."""
    return ImplementationHints(
        preserve_route_behavior=True,
        event_machine_source=event_machine_source,
        primary_schedule_role=primary_schedule_role,
        notes=("typed semantic surface added without route-helper behavior changes",),
    )


def _combined_request_text(
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> str:
    """Assemble the request text used for semantic cue detection."""
    parts = [description or ""]
    if instrument_type:
        parts.append(str(instrument_type))
    raw_description = getattr(term_sheet, "raw_description", "")
    if raw_description:
        parts.append(raw_description)
    return "\n".join(part for part in parts if part)


def _looks_like_ranked_observation_basket_request(text: str) -> bool:
    """Return whether the request appears to describe the canonical basket slice."""
    lower = text.lower()
    return any(
        cue in lower
        for cue in (
            "himalaya",
            "ranked observation",
            "ranked selection",
            "best remaining",
            "remaining constituents",
            "remove selected",
            "lock selected",
            "basket path payoff",
        )
    )


def _extract_constituents(text: str, term_sheet) -> tuple[str, ...]:
    """Extract basket constituents from structured fields or request text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("constituents", "underliers", "basket_names"):
        value = parameters.get(key)
        if value:
            if isinstance(value, str):
                return _parse_name_list(value)
            return _tuple(value)

    stopwords = {
        "A",
        "AND",
        "AT",
        "BEST",
        "BASKET",
        "BESTOF",
        "CONSTITUENTS",
        "DATE",
        "DATES",
        "HIMALAYA",
        "LOCK",
        "MATURITY",
        "OBSERVATION",
        "OBSERVATIONS",
        "PAYOFF",
        "PERFORMER",
        "RANKED",
        "REMOVE",
        "RETURN",
        "SELECT",
        "SELECTED",
        "SELECTION",
        "SIMPLE",
        "THE",
        "WITH",
    }
    tokens = re.findall(r"\b[A-Z][A-Z0-9_.-]{1,}\b", text)
    constituents = []
    for token in tokens:
        upper = token.upper()
        if upper in stopwords:
            continue
        if upper not in constituents:
            constituents.append(upper)
    return tuple(constituents)


def _extract_reference_entities(text: str, term_sheet) -> tuple[str, ...]:
    """Extract nth-to-default reference entities from structured fields or free text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("reference_entities", "names", "constituents", "basket_names", "underliers"):
        value = parameters.get(key)
        if value:
            if isinstance(value, str):
                return _parse_name_list(value)
            return _tuple(value)
    return _extract_constituents(text, term_sheet)


def _extract_reference_weights(text: str, term_sheet) -> tuple[float, ...] | None:
    """Extract optional name-aligned basket weights from structured fields or text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    raw_weights = None
    for key in ("reference_weights", "basket_weights", "exposure_weights", "weights"):
        value = parameters.get(key)
        if value is not None and value != "":
            raw_weights = value
            break

    if raw_weights is None:
        match = re.search(
            r"(?:basket\s+)?weights?\s*(?:of|[:=])?\s*"
            r"((?:[0-9]+(?:\.[0-9]+)?\s*%?\s*[,;/]\s*)+"
            r"[0-9]+(?:\.[0-9]+)?\s*%?)",
            text,
            flags=re.IGNORECASE,
        )
        if match is None:
            return None
        raw_weights = re.split(r"[,;/]", match.group(1))
    elif isinstance(raw_weights, str):
        raw_weights = re.split(r"[,;/]", raw_weights)

    normalized: list[float] = []
    try:
        values = tuple(raw_weights)
    except TypeError as exc:
        raise ValueError("Nth-to-default reference weights must be a sequence.") from exc
    for value in values:
        parsed = _parse_decimal_or_percent(value)
        if parsed is None:
            raise ValueError("Nth-to-default reference weights must be numeric.")
        normalized.append(parsed)
    return tuple(normalized)


def _extract_credit_spread(text: str, term_sheet) -> float | None:
    """Extract an optional representative decimal annual credit-spread quote."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("spread", "credit_spread", "market_credit_spread"):
        parsed = _parse_decimal_or_percent(parameters.get(key))
        if parsed is not None:
            return parsed
    for key in ("spread_bps", "credit_spread_bps"):
        value = parameters.get(key)
        if value is None:
            continue
        try:
            return float(value) / 10_000.0
        except (TypeError, ValueError):
            raise ValueError("Nth-to-default credit spread must be numeric.") from None

    match = re.search(
        r"(?:credit\s+)?spread\s*(?:of|[:=])?\s*"
        r"([0-9]+(?:\.[0-9]+)?)\s*(bp|bps|basis\s+points?|%)?",
        text,
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    value = float(match.group(1))
    unit = str(match.group(2) or "").strip().lower()
    if unit in {"bp", "bps"} or unit.startswith("basis"):
        return value / 10_000.0
    if unit == "%":
        return value / 100.0
    return _parse_decimal_or_percent(value)


def _parse_name_list(value: str) -> tuple[str, ...]:
    """Parse a comma-separated or slash-separated name list."""
    tokens = re.split(r"[,;/]|(?:\band\b)", value)
    cleaned: list[str] = []
    for token in tokens:
        text = token.strip().strip(".")
        if text and text not in cleaned:
            cleaned.append(text)
    return tuple(cleaned)


def _extract_observation_schedule(text: str, term_sheet) -> tuple[str, ...]:
    """Extract the ordered observation schedule from structured fields or text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("observation_schedule", "observation_dates"):
        value = parameters.get(key)
        if value:
            if isinstance(value, str):
                return _parse_name_list(value)
            return _normalize_schedule(value)

    schedule = []
    for match in re.finditer(r"\b\d{4}-\d{2}-\d{2}\b", text):
        value = match.group(0)
        if value not in schedule:
            schedule.append(value)
    return tuple(schedule)


def _extract_trigger_rank(text: str, term_sheet) -> int:
    """Extract the nth-default trigger rank from structured fields or free text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("trigger_rank", "default_trigger_n", "n_th", "nth", "rank"):
        value = parameters.get(key)
        if value is None:
            continue
        try:
            rank = int(value)
        except (TypeError, ValueError):
            continue
        if rank > 0:
            return rank

    lower = text.lower()
    ordinal_ranks = {
        "first": 1,
        "second": 2,
        "third": 3,
        "fourth": 4,
        "fifth": 5,
        "sixth": 6,
        "seventh": 7,
        "eighth": 8,
        "ninth": 9,
        "tenth": 10,
    }
    for ordinal, rank in ordinal_ranks.items():
        if f"{ordinal} to default" in lower or f"{ordinal}-to-default" in lower:
            return rank

    match = re.search(r"\b(\d+)(?:st|nd|rd|th)?[-\s]+to[-\s]+default\b", lower)
    if match is not None:
        rank = int(match.group(1))
        if rank > 0:
            return rank
    return 1


def _extract_reference_pool_size(text: str, term_sheet) -> int:
    """Extract the reference-portfolio size for basket-credit tranche requests."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("reference_pool_size", "portfolio_size", "n_names", "names"):
        value = parameters.get(key)
        if value is None:
            continue
        try:
            size = int(value)
        except (TypeError, ValueError):
            continue
        if size >= 2:
            return size

    match = re.search(r"\b(\d+)\s*-\s*name\b", text, flags=re.IGNORECASE)
    if match is None:
        match = re.search(r"\b(\d+)\s+names?\b", text, flags=re.IGNORECASE)
    if match is not None:
        return max(int(match.group(1)), 2)
    return 0


def _parse_decimal_or_percent(value: object) -> float | None:
    """Parse a numeric text/number, accepting percent inputs such as ``3%``."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        is_percent = text.endswith("%")
        if is_percent:
            text = text[:-1].strip()
        try:
            number = float(text)
        except ValueError:
            return None
        return number / 100.0 if is_percent or number > 1.0 else number
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number / 100.0 if number > 1.0 else number


def _extract_tranche_point(text: str, term_sheet, *, label: str) -> float | None:
    """Extract one tranche attachment/detachment point from structured fields or text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in (label, f"{label}_point", f"{label}_pct"):
        parsed = _parse_decimal_or_percent(parameters.get(key))
        if parsed is not None:
            return parsed

    pattern = rf"{label}\s+point\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*%?"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if match is None:
        pattern = rf"{label}\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*%?"
        match = re.search(pattern, text, flags=re.IGNORECASE)
    if match is None:
        return None
    token = match.group(1)
    has_percent = "%" in match.group(0)
    value = float(token)
    return value / 100.0 if has_percent or value > 1.0 else value


def _extract_reference_index(text: str, term_sheet) -> str:
    """Extract the reference index for range-accrual style requests."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("reference_index", "index", "underlier_index", "underlier", "rate_index"):
        value = parameters.get(key)
        if value:
            return str(value).strip().upper()

    match = re.search(
        r"\b(SOFR|SONIA|ESTR|€STR|EURIBOR(?:\s*\d+[MY])?|LIBOR(?:\s*\d+[MY])?|CMS\d+[MY]?|CMT\d+[MY]?|TONA|BBSW)\b",
        text,
        flags=re.IGNORECASE,
    )
    if match is None:
        return ""
    return match.group(1).strip().upper().replace("€", "E")


_DAY_COUNT_ALIASES = {
    "act360": "ACT_360",
    "act/360": "ACT_360",
    "act_360": "ACT_360",
    "act365": "ACT_365",
    "act/365": "ACT_365",
    "act_365": "ACT_365",
    "30360": "THIRTY_360",
    "30/360": "THIRTY_360",
    "30_360": "THIRTY_360",
    "thirty360": "THIRTY_360",
    "thirty/360": "THIRTY_360",
    "thirty_360": "THIRTY_360",
}


def _normalize_day_count_token(value: object | None) -> str:
    """Normalize common day-count spellings into canonical enum-style labels."""
    text = str(value or "").strip().lower()
    if not text:
        return ""
    condensed = re.sub(r"[\s\-]+", "_", text)
    compact = condensed.replace("_", "")
    return _DAY_COUNT_ALIASES.get(condensed, _DAY_COUNT_ALIASES.get(compact, ""))


def _extract_leg_day_count(text: str, term_sheet, *, leg_label: str) -> str:
    """Extract one leg-specific day-count token from structured fields or free text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in (f"{leg_label}_day_count", f"{leg_label}_leg_day_count"):
        normalized = _normalize_day_count_token(parameters.get(key))
        if normalized:
            return normalized

    match = re.search(
        rf"{leg_label}\s+leg\s*:\s*[^.\n]*?\b(30/360|act/360|act/365|thirty[_/\-\s]*360)\b",
        text,
        flags=re.IGNORECASE,
    )
    if match is None:
        return ""
    return _normalize_day_count_token(match.group(1))


def _extract_swaption_rate_index(text: str, term_sheet) -> str:
    """Extract the swaption floating-leg index from structured fields or free text."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    for key in ("rate_index", "reference_index", "float_index", "forecast_curve"):
        value = parameters.get(key)
        if value:
            return str(value).strip().upper().replace("_", "-")

    explicit_patterns = (
        (r"\b(?:USD[-\s]?)?SOFR[-\s]?3M\b", "USD-SOFR-3M"),
        (r"\b3M\s+SOFR\b", "USD-SOFR-3M"),
        (r"\b(?:USD[-\s]?)?SOFR\b", "SOFR"),
        (r"\b(?:EUR[-\s]?)?EURIBOR[-\s]?3M\b", "EURIBOR-3M"),
        (r"\b(?:GBP[-\s]?)?SONIA\b", "SONIA"),
    )
    for pattern, normalized in explicit_patterns:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return normalized
    return ""


def _extract_curve_name_from_text(text: str, *, role: str) -> str:
    """Extract one curve-name hint from the request text."""
    patterns = (
        (
            r"use\s+the\s+([A-Z0-9._-]+)\s+curve\s+for\s+discounting",
            r"discounting\s+with\s+the\s+([A-Z0-9._-]+)\s+curve",
        )
        if role == "discount"
        else (
            r"the\s+([A-Z0-9._-]+)\s+forecast\s+curve",
            r"([A-Z0-9._-]+)\s+forecast\s+curve",
        )
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match is not None:
            return str(match.group(1)).strip()
    return ""


def _extract_swaption_term_fields(text: str, term_sheet) -> Mapping[str, object]:
    """Extract bounded swaption convention fields needed by comparison routes."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    fixed_leg_day_count = _extract_leg_day_count(text, term_sheet, leg_label="fixed")
    float_leg_day_count = _extract_leg_day_count(text, term_sheet, leg_label="float")
    rate_index = _extract_swaption_rate_index(text, term_sheet)
    discount_curve_name = str(
        parameters.get("discount_curve")
        or _extract_curve_name_from_text(text, role="discount")
        or ""
    ).strip()
    forecast_curve_name = str(
        parameters.get("forecast_curve")
        or _extract_curve_name_from_text(text, role="forecast")
        or ""
    ).strip()
    swap_start = (
        parameters.get("swap_start")
        or parameters.get("start_date")
        or parameters.get("effective_date")
    )
    swap_end = (
        parameters.get("swap_end")
        or parameters.get("end_date")
        or parameters.get("termination_date")
        or parameters.get("maturity_date")
    )
    swap_frequency = (
        parameters.get("swap_frequency")
        or parameters.get("frequency")
        or parameters.get("fixed_frequency")
    )
    schedule_stub_type = parameters.get("schedule_stub_type") or parameters.get("stub_type")
    schedule_roll_convention = (
        parameters.get("schedule_roll_convention")
        or parameters.get("roll_convention")
    )

    fields: dict[str, object] = {}
    if swap_start not in {None, ""}:
        fields["swap_start"] = swap_start
    if swap_end not in {None, ""}:
        fields["swap_end"] = swap_end
    if swap_frequency not in {None, ""}:
        fields["swap_frequency"] = swap_frequency
    if schedule_stub_type not in {None, ""}:
        fields["schedule_stub_type"] = schedule_stub_type
    if schedule_roll_convention not in {None, ""}:
        fields["schedule_roll_convention"] = schedule_roll_convention
    if fixed_leg_day_count:
        fields["fixed_leg_day_count"] = fixed_leg_day_count
    if float_leg_day_count:
        fields["float_leg_day_count"] = float_leg_day_count
    if rate_index:
        fields["rate_index"] = rate_index
    if discount_curve_name:
        fields["discount_curve_name"] = discount_curve_name
    if forecast_curve_name:
        fields["forecast_curve_name"] = forecast_curve_name
    if rate_index or forecast_curve_name:
        fields["curve_roles"] = {
            "discount_curve_role": "discount_curve",
            "forecast_curve_role": "forward_curve",
            "rate_index": rate_index or forecast_curve_name,
        }
    fields.update(_extract_swaption_comparison_regime(text, term_sheet))
    return fields


def _extract_swaption_comparison_regime(text: str, term_sheet) -> Mapping[str, object]:
    """Extract one explicit cross-method comparison regime for swaptions."""
    parameters = getattr(term_sheet, "parameters", {}) or {}

    comparison_model = str(
        parameters.get("comparison_model")
        or parameters.get("model")
        or parameters.get("model_name")
        or ""
    ).strip().lower()

    explicit_hull_white = bool(
        comparison_model in {"hull_white", "hull_white_1f", "hw"}
        or re.search(r"\bhull[-\s]?white\b", text, flags=re.IGNORECASE)
    )

    mean_reversion = (
        parameters.get("comparison_mean_reversion")
        or parameters.get("mean_reversion")
        or parameters.get("a")
    )
    if mean_reversion is None:
        match = re.search(
            r"\bmean\s+reversion\b[^.\n]*?\ba\s*=\s*(-?\d+(?:\.\d+)?%?)",
            text,
            flags=re.IGNORECASE,
        )
        if match is None:
            match = re.search(
                r"\bmean\s+reversion\s*[:=]?\s*(-?\d+(?:\.\d+)?%?)",
                text,
                flags=re.IGNORECASE,
            )
        if match is not None:
            mean_reversion = match.group(1)

    sigma = (
        parameters.get("comparison_sigma")
        or parameters.get("short_rate_vol")
        or parameters.get("sigma")
    )
    if sigma is None:
        match = re.search(
            r"\b(?:short[-\s]?rate\s+)?vol(?:atility)?\b[^.\n]*?\bsigma\s*=\s*(-?\d+(?:\.\d+)?%?)",
            text,
            flags=re.IGNORECASE,
        )
        if match is None:
            match = re.search(
                r"\bsigma\s*=\s*(-?\d+(?:\.\d+)?%?)",
                text,
                flags=re.IGNORECASE,
            )
        if match is not None:
            sigma = match.group(1)

    if not explicit_hull_white and mean_reversion is None and sigma is None:
        return {}

    fields: dict[str, object] = {"comparison_model_name": "hull_white_1f"}
    if mean_reversion is not None:
        fields["comparison_mean_reversion"] = _normalize_rate_decimal(mean_reversion)
    if sigma is not None:
        fields["comparison_sigma"] = _normalize_rate_decimal(sigma)
    fields["comparison_quote_family"] = "implied_vol"
    fields["comparison_quote_convention"] = "black"
    fields["comparison_quote_subject"] = "swaption"
    return fields


def _extract_percentages(text: str) -> tuple[float, ...]:
    """Extract percentage-looking values from free text as decimal rates."""
    values: list[float] = []
    for match in re.finditer(r"(-?\d+(?:\.\d+)?)\s*%", text):
        values.append(_normalize_rate_decimal(match.group(1) + "%"))
    return tuple(values)


def _extract_range_accrual_coupon_definition(text: str, term_sheet) -> Mapping[str, object]:
    """Extract the coupon definition for a range-accrual request."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    coupon_rate = parameters.get("coupon_rate")
    if coupon_rate is None:
        coupon_rate = parameters.get("coupon")
    if coupon_rate is None:
        coupon_rate = parameters.get("fixed_coupon")
    if coupon_rate is None:
        percentages = _extract_percentages(text)
        if percentages:
            coupon_rate = percentages[0]
    if coupon_rate is None:
        return {}
    return {
        "coupon_rate": _normalize_rate_decimal(coupon_rate),
        "coupon_style": str(parameters.get("coupon_style", "fixed_rate_if_in_range")).strip()
        or "fixed_rate_if_in_range",
    }


def _extract_range_accrual_range_condition(text: str, term_sheet) -> Mapping[str, object]:
    """Extract the accrual range bounds for a range-accrual request."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    lower_bound = parameters.get("lower_bound", parameters.get("lower_barrier"))
    upper_bound = parameters.get("upper_bound", parameters.get("upper_barrier"))
    if lower_bound is None or upper_bound is None:
        match = re.search(
            r"\bbetween\s+(-?\d+(?:\.\d+)?)\s*%\s+and\s+(-?\d+(?:\.\d+)?)\s*%",
            text,
            flags=re.IGNORECASE,
        )
        if match is not None:
            lower_bound = match.group(1) + "%"
            upper_bound = match.group(2) + "%"
    if lower_bound is None or upper_bound is None:
        percentages = _extract_percentages(text)
        if len(percentages) >= 3:
            lower_bound = percentages[1]
            upper_bound = percentages[2]
    if lower_bound is None or upper_bound is None:
        return {}
    return {
        "lower_bound": _normalize_rate_decimal(lower_bound),
        "upper_bound": _normalize_rate_decimal(upper_bound),
        "inclusive_lower": bool(parameters.get("inclusive_lower", True)),
        "inclusive_upper": bool(parameters.get("inclusive_upper", True)),
    }


def _extract_range_accrual_callability(text: str, term_sheet) -> Mapping[str, object]:
    """Extract optional callability hooks attached to the trade-entry payload."""
    parameters = getattr(term_sheet, "parameters", {}) or {}
    call_schedule = ()
    for key in ("call_schedule", "call_dates", "issuer_call_dates"):
        value = parameters.get(key)
        if value:
            call_schedule = (
                _parse_name_list(value)
                if isinstance(value, str)
                else _normalize_schedule(value)
            )
            break
    if not call_schedule:
        return {}
    return {
        "call_schedule": call_schedule,
        "call_style": str(parameters.get("call_style", "issuer_callable")).strip()
        or "issuer_callable",
    }


def _normalize_rate_decimal(value) -> float:
    """Normalize user-facing percentages and decimal rates onto a decimal rate."""
    if isinstance(value, (int, float)):
        number = float(value)
        return number / 100.0 if abs(number) > 1.0 else number
    text = str(value or "").strip()
    if not text:
        raise ValueError("Rate value cannot be empty.")
    is_percent = text.endswith("%")
    if is_percent:
        text = text[:-1].strip()
    number = float(text)
    if is_percent or abs(number) > 1.0:
        return number / 100.0
    return number


def _normalize_coupon_definition(payload: Mapping[str, object] | None) -> MappingProxyType:
    """Normalize the range-accrual coupon definition onto a stable mapping."""
    payload = dict(payload or {})
    coupon_rate = payload.get("coupon_rate")
    if coupon_rate is None:
        raise ValueError("Range accrual contract requires coupon_definition.coupon_rate.")
    return _freeze_mapping(
        {
            "coupon_rate": _normalize_rate_decimal(coupon_rate),
            "coupon_style": str(payload.get("coupon_style", "fixed_rate_if_in_range")).strip()
            or "fixed_rate_if_in_range",
        }
    )


def _normalize_range_condition(payload: Mapping[str, object] | None) -> MappingProxyType:
    """Normalize the range-accrual barrier/range condition."""
    payload = dict(payload or {})
    lower_bound = payload.get("lower_bound")
    upper_bound = payload.get("upper_bound")
    if lower_bound is None or upper_bound is None:
        raise ValueError("Range accrual contract requires lower_bound and upper_bound.")
    return _freeze_mapping(
        {
            "lower_bound": _normalize_rate_decimal(lower_bound),
            "upper_bound": _normalize_rate_decimal(upper_bound),
            "inclusive_lower": bool(payload.get("inclusive_lower", True)),
            "inclusive_upper": bool(payload.get("inclusive_upper", True)),
        }
    )


def _default_range_accrual_settlement_profile() -> Mapping[str, object]:
    """Return the canonical settlement profile for the initial range-accrual slice."""
    return {
        "coupon_settlement": "coupon_period_cash_settlement",
        "principal_settlement": "principal_at_maturity",
    }


def _normalize_settlement_profile(payload: Mapping[str, object] | None) -> MappingProxyType:
    """Normalize the settlement profile for the range-accrual contract."""
    payload = dict(_default_range_accrual_settlement_profile() if payload is None else payload)
    normalized: dict[str, object] = {
        "coupon_settlement": str(
            payload.get("coupon_settlement", "coupon_period_cash_settlement")
        ).strip()
        or "coupon_period_cash_settlement",
        "principal_settlement": str(
            payload.get("principal_settlement", "principal_at_maturity")
        ).strip()
        or "principal_at_maturity",
    }
    principal_redemption = payload.get("principal_redemption")
    if principal_redemption not in {None, ""}:
        normalized["principal_redemption"] = float(principal_redemption)
    return _freeze_mapping(normalized)


def _normalize_callability(payload: Mapping[str, object] | None) -> MappingProxyType:
    """Normalize optional callability hooks without promoting the trade to a callable slice."""
    payload = dict(payload or {})
    call_schedule = payload.get("call_schedule") or ()
    normalized_schedule = (
        _parse_name_list(call_schedule)
        if isinstance(call_schedule, str)
        else _normalize_schedule(call_schedule)
    )
    if not normalized_schedule:
        return MappingProxyType({})
    return _freeze_mapping(
        {
            "call_schedule": normalized_schedule,
            "call_style": str(payload.get("call_style", "issuer_callable")).strip()
            or "issuer_callable",
        }
    )


def _normalize_range_accrual_dynamic_features(
    payload: Mapping[str, object] | None,
) -> MappingProxyType:
    """Normalize unsupported dynamic range-accrual hooks for fail-closed admission."""
    payload = dict(payload or {})
    normalized: dict[str, object] = {}

    interruption_events = (
        payload.get("interruption_events")
        or payload.get("interruptions")
        or payload.get("accrual_interruptions")
        or ()
    )
    if isinstance(interruption_events, str):
        interruption_events = _parse_name_list(interruption_events)
    elif isinstance(interruption_events, (tuple, list, set, frozenset)):
        interruption_events = tuple(
            str(item).strip()
            for item in interruption_events
            if str(item).strip()
        )
    else:
        interruption_events = (str(interruption_events).strip(),)
    if interruption_events:
        normalized["interruption_events"] = interruption_events

    barrier_state = payload.get("barrier_state")
    if not barrier_state:
        barrier_state = {
            key: payload[key]
            for key in (
                "barrier_events",
                "knockout_condition",
                "knock_out",
                "knock_in",
            )
            if key in payload and payload[key] is not None and payload[key] != ""
        }
    if barrier_state:
        normalized["barrier_state"] = (
            dict(barrier_state)
            if isinstance(barrier_state, Mapping)
            else {"condition": barrier_state}
        )

    return _freeze_mapping(normalized)


def _normalize_instrument_alias(instrument_type: str | None) -> str:
    """Return a normalized request instrument alias for registry-driven matching."""
    return str(instrument_type or "").strip().lower().replace(" ", "_")


_GENERIC_SEMANTIC_DRAFT_ALIASES = frozenset({
    "",
    "option",
    "product",
    "instrument",
    "derivative",
    "security",
    "basket_option",
    "basket_path_payoff",
})


def _matches_semantic_draft_profile(
    text: str,
    instrument_type: str | None,
    *,
    profile: SemanticDraftMatcherProfile,
) -> bool:
    """Return whether request text/instrument matches one declarative drafting profile."""
    lower = text.lower()
    normalized_instrument = _normalize_instrument_alias(instrument_type)
    if normalized_instrument:
        if normalized_instrument in profile.instrument_aliases:
            return True
        if normalized_instrument not in _GENERIC_SEMANTIC_DRAFT_ALIASES:
            return False
    if any(cue in lower for cue in profile.negative_cues):
        return False
    return any(cue in lower for cue in profile.positive_cues)


def _resolve_semantic_draft_variant(
    text: str,
    instrument_type: str | None,
    *,
    variants: tuple[SemanticDraftVariantProfile, ...],
    default_variant: str,
) -> str:
    """Return the declared semantic wrapper variant for one request family."""
    normalized_instrument = _normalize_instrument_alias(instrument_type)
    for variant in variants:
        if normalized_instrument and normalized_instrument in variant.instrument_aliases:
            return variant.variant_key
    lower = text.lower()
    for variant in variants:
        if any(cue in lower for cue in variant.selection_cues):
            return variant.variant_key
    return default_variant


_SEMANTIC_DRAFT_MATCHER_PROFILES = MappingProxyType(
    {
        "quanto_option": SemanticDraftMatcherProfile(
            rule_name="quanto_option",
            instrument_aliases=("quanto_option",),
            positive_cues=(
                "quanto option",
                "quanto",
                "cross currency option",
                "cross-currency option",
                "fx option",
                "fx-linked option",
            ),
        ),
        "callable_bond": SemanticDraftMatcherProfile(
            rule_name="callable_bond",
            instrument_aliases=("callable_bond",),
            positive_cues=(
                "callable bond",
                "issuer call",
                "call schedule",
                "call dates",
                "callable debt",
            ),
        ),
        "range_accrual": SemanticDraftMatcherProfile(
            rule_name="range_accrual",
            instrument_aliases=(
                "range_accrual",
                "range_accrual_note",
                "range_note",
                "callable_range_note",
                "callable_range_accrual",
            ),
            positive_cues=(
                "range accrual",
                "range note",
                "coupon accrues if",
                "coupon accrues when",
                "accrues when",
                "accrues if",
            ),
        ),
        "vanilla_option": SemanticDraftMatcherProfile(
            rule_name="vanilla_option",
            instrument_aliases=("european_option", "american_option"),
            positive_cues=(
                "vanilla option",
                "european option",
                "european call",
                "european put",
                "call on",
                "put on",
                "option on",
            ),
            negative_cues=(
                "callable bond",
                "callable debt",
                "basket",
                "digital",
                "asian",
                "barrier",
                "lookback",
                "variance swap",
                "swaption",
                "caplet",
                "floorlet",
                "range accrual",
            ),
        ),
        "rate_style_swaption": SemanticDraftMatcherProfile(
            rule_name="rate_style_swaption",
            instrument_aliases=("swaption", "bermudan_swaption"),
            positive_cues=(
                "swaption",
                "fixed-for-floating",
                "forward swap",
                "swap rate",
                "swap exercise",
            ),
        ),
        "period_rate_option_strip": SemanticDraftMatcherProfile(
            rule_name="period_rate_option_strip",
            instrument_aliases=(
                "cap",
                "floor",
                "period_rate_option_strip",
            ),
            positive_cues=(
                "interest rate cap",
                "interest rate floor",
                "rate cap",
                "rate floor",
                "caplet",
                "floorlet",
                "cap strip",
                "floor strip",
                "caplet stack",
                "floorlet stack",
                "cap/floor",
                "cap floor",
            ),
        ),
        "credit_default_swap": SemanticDraftMatcherProfile(
            rule_name="credit_default_swap",
            instrument_aliases=("credit_default_swap", "cds"),
            positive_cues=(
                "credit default swap",
                "single-name cds",
                "single name cds",
                " cds ",
                "protection leg",
                "premium leg",
                "reference entity",
            ),
            negative_cues=(
                "nth to default",
                "nth-to-default",
                "first to default",
                "basket cds",
                "default correlation",
            ),
        ),
        "nth_to_default": SemanticDraftMatcherProfile(
            rule_name="nth_to_default",
            instrument_aliases=("nth_to_default",),
            positive_cues=(
                "nth to default",
                "nth-to-default",
                "first to default",
                "first-to-default",
                "second to default",
                "second-to-default",
                "basket cds",
                "default correlation",
            ),
        ),
        "credit_basket_tranche": SemanticDraftMatcherProfile(
            rule_name="credit_basket_tranche",
            instrument_aliases=("cdo", "cdo_tranche", "tranche"),
            positive_cues=(
                "cdo tranche",
                "synthetic cdo",
                "mezzanine tranche",
                "senior tranche",
                "equity tranche",
                "attachment point",
                "detachment point",
            ),
        ),
    }
)


_VANILLA_OPTION_DRAFT_VARIANTS = (
    SemanticDraftVariantProfile(
        variant_key="american_option",
        instrument_aliases=("american_option",),
    ),
    SemanticDraftVariantProfile(
        variant_key="european_option",
        instrument_aliases=("european_option",),
    ),
)


_RATE_STYLE_SWAPTION_DRAFT_VARIANTS = (
    SemanticDraftVariantProfile(
        variant_key="bermudan_swaption",
        instrument_aliases=("bermudan_swaption",),
        selection_cues=(
            "bermudan swaption",
            "style: bermudan",
            "irregular exercise",
            "exercise dates:",
        ),
    ),
    SemanticDraftVariantProfile(
        variant_key="swaption",
    ),
)


_RATE_CAP_FLOOR_DRAFT_VARIANTS = (
    SemanticDraftVariantProfile(
        variant_key="floor",
        instrument_aliases=("floor",),
        selection_cues=("floorlet", "interest rate floor", "rate floor", "floor strip"),
    ),
    SemanticDraftVariantProfile(
        variant_key="cap",
        instrument_aliases=("cap",),
        selection_cues=("caplet", "interest rate cap", "rate cap", "cap strip"),
    ),
)


_RATE_CAP_FLOOR_WRAPPER_PROFILES = MappingProxyType(
    {
        "cap": MappingProxyType(
            {
                "option_type": "call",
                "obligation_id": "cap_period_cashflow",
                "amount_expression": "caplet_cashflow",
            }
        ),
        "floor": MappingProxyType(
            {
                "option_type": "put",
                "obligation_id": "floor_period_cashflow",
                "amount_expression": "floorlet_cashflow",
            }
        ),
    }
)


def _looks_like_quanto_option_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a quanto option."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["quanto_option"],
    )


def _looks_like_callable_bond_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a callable bond."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["callable_bond"],
    )


def _looks_like_range_accrual_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe the initial range-accrual slice."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["range_accrual"],
    )


def _looks_like_vanilla_option_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a vanilla option."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["vanilla_option"],
    )


def _looks_like_rate_style_swaption_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a simple rate-style swaption."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["rate_style_swaption"],
    )


def _looks_like_rate_cap_floor_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a cap/floor strip."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["period_rate_option_strip"],
    )


def _looks_like_credit_default_swap_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a single-name CDS."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["credit_default_swap"],
    )


def _looks_like_nth_to_default_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe an nth-to-default basket."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["nth_to_default"],
    )


def _looks_like_cdo_tranche_request(text: str, instrument_type: str | None) -> bool:
    """Return whether the request appears to describe a tranche-style credit basket."""
    return _matches_semantic_draft_profile(
        text,
        instrument_type,
        profile=_SEMANTIC_DRAFT_MATCHER_PROFILES["credit_basket_tranche"],
    )

def _draft_ranked_observation_basket_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a ranked-observation basket contract from request text."""
    del instrument_type
    constituents = _extract_constituents(text, term_sheet)
    observation_schedule = _extract_observation_schedule(text, term_sheet)
    if not observation_schedule:
        raise ValueError(
            "Semantic ranked observation basket request requires an observation schedule."
        )
    if len(constituents) < 2:
        raise ValueError(
            "Semantic ranked observation basket request requires at least two constituents."
        )
    return make_ranked_observation_basket_contract(
        description=description,
        constituents=constituents,
        observation_schedule=observation_schedule,
    )


def _draft_quanto_option_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a quanto option contract from request text."""
    del instrument_type
    underliers = _extract_primary_underlier(text, term_sheet)
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=("expiry_date", "expiry", "exercise_date"),
    )
    if not underliers:
        raise ValueError(
            "Semantic quanto option request requires an identifiable underlier."
        )
    if not observation_schedule:
        raise ValueError(
            "Semantic quanto option request requires an expiry or exercise schedule."
        )
    parameters = getattr(term_sheet, "parameters", {}) or {}
    return make_quanto_option_contract(
        description=description,
        underliers=underliers,
        observation_schedule=observation_schedule,
        underlier_currency=parameters.get("underlier_currency"),
        domestic_currency=parameters.get("domestic_currency"),
        fx_pair=parameters.get("fx_pair") or parameters.get("currency_pair"),
        underlier_vol_surface_key=parameters.get("underlier_vol_surface_key"),
        fx_vol_surface_key=parameters.get("fx_vol_surface_key"),
        quanto_correlation_key=parameters.get("quanto_correlation_key"),
    )


def _draft_range_accrual_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a range-accrual contract from request text."""
    del instrument_type
    reference_index = _extract_reference_index(text, term_sheet)
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=(
            "observation_schedule",
            "observation_dates",
            "fixing_schedule",
            "fixing_dates",
        ),
    )
    coupon_definition = _extract_range_accrual_coupon_definition(text, term_sheet)
    range_condition = _extract_range_accrual_range_condition(text, term_sheet)
    callability = _extract_range_accrual_callability(text, term_sheet)
    missing_fields: list[str] = []
    if not reference_index:
        missing_fields.append("reference_index")
    if not coupon_definition:
        missing_fields.append("coupon_definition")
    if not range_condition:
        missing_fields.append("range_condition")
    if not observation_schedule:
        missing_fields.append("observation_schedule")
    if missing_fields:
        joined = ", ".join(missing_fields)
        raise ValueError(f"Semantic range accrual request requires {joined}.")
    return make_range_accrual_contract(
        description=description,
        reference_index=reference_index,
        observation_schedule=observation_schedule,
        coupon_definition=coupon_definition,
        range_condition=range_condition,
        settlement_profile=_default_range_accrual_settlement_profile(),
        callability=callability,
    )


def _draft_callable_bond_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a callable-bond contract from request text."""
    del instrument_type
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=("call_schedule", "call_dates", "observation_schedule", "observation_dates"),
    )
    if not observation_schedule:
        raise ValueError(
            "Semantic callable bond request requires a call or exercise schedule."
        )
    return make_callable_bond_contract(
        description=description,
        observation_schedule=observation_schedule,
    )


def _draft_vanilla_option_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a vanilla or bounded early-exercise option contract from request text."""
    underliers = _extract_primary_underlier(text, term_sheet)
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=("expiry_date", "expiry", "exercise_date", "observation_schedule", "observation_dates"),
    )
    if not underliers:
        raise ValueError(
            "Semantic vanilla option request requires an identifiable underlier."
        )
    if not observation_schedule:
        raise ValueError(
            "Semantic vanilla option request requires an expiry or exercise schedule."
        )
    variant_key = _resolve_semantic_draft_variant(
        text,
        instrument_type,
        variants=_VANILLA_OPTION_DRAFT_VARIANTS,
        default_variant="european_option",
    )
    if variant_key == "american_option":
        return make_american_option_contract(
            description=description,
            underliers=underliers,
            observation_schedule=observation_schedule,
            preferred_method="pde_solver",
            exercise_style="bermudan" if len(observation_schedule) > 1 else "american",
        )
    return make_vanilla_option_contract(
        description=description,
        underliers=underliers,
        observation_schedule=observation_schedule,
    )


def _draft_rate_style_swaption_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a rate-style swaption contract from request text."""
    exercise_line = re.search(
        r"exercise dates\s*:\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    observation_schedule = (
        tuple(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", exercise_line.group(1)))
        if exercise_line is not None
        else _split_supported_dates(
            text,
            term_sheet,
            parameter_keys=(
                "expiry_date",
                "expiry",
                "exercise_date",
                "exercise_dates",
                "observation_schedule",
                "observation_dates",
            ),
        )
    )
    if not observation_schedule:
        raise ValueError(
            "Semantic rate-style swaption request requires an exercise schedule."
        )
    variant_key = _resolve_semantic_draft_variant(
        text,
        instrument_type,
        variants=_RATE_STYLE_SWAPTION_DRAFT_VARIANTS,
        default_variant="swaption",
    )
    return make_rate_style_swaption_contract(
        description=description,
        observation_schedule=observation_schedule,
        preferred_method="rate_tree" if variant_key == "bermudan_swaption" else "analytical",
        exercise_style="bermudan" if variant_key == "bermudan_swaption" else "european",
        term_fields=_extract_swaption_term_fields(text, term_sheet),
    )


def _draft_period_rate_option_strip_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a cap/floor strip semantic contract from request text."""
    normalized_instrument = _resolve_semantic_draft_variant(
        text,
        instrument_type,
        variants=_RATE_CAP_FLOOR_DRAFT_VARIANTS,
        default_variant="cap",
    )
    return make_period_rate_option_strip_contract(
        description=description,
        instrument_class=normalized_instrument,
        observation_schedule=_extract_rate_cap_floor_schedule(
            text,
            term_sheet,
            instrument_class=normalized_instrument,
        ),
    )


def _draft_credit_basket_tranche_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a tranche-style credit basket contract from request text."""
    del instrument_type
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=(
            "maturity_date",
            "end_date",
            "observation_schedule",
            "observation_dates",
        ),
    )
    if not observation_schedule:
        raise ValueError(
            "Semantic credit-basket tranche request requires a maturity schedule."
        )
    reference_pool_size = _extract_reference_pool_size(text, term_sheet)
    if reference_pool_size < 2:
        raise ValueError(
            "Semantic credit-basket tranche request requires a reference-pool size."
        )
    attachment = _extract_tranche_point(text, term_sheet, label="attachment")
    detachment = _extract_tranche_point(text, term_sheet, label="detachment")
    if attachment is None or detachment is None:
        raise ValueError(
            "Semantic credit-basket tranche request requires attachment and detachment points."
        )
    return make_credit_basket_tranche_contract(
        description=description,
        observation_schedule=observation_schedule,
        reference_pool_size=reference_pool_size,
        attachment=attachment,
        detachment=detachment,
    )


def _draft_nth_to_default_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft an nth-to-default contract from request text."""
    del instrument_type
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=(
            "maturity_date",
            "end_date",
            "observation_schedule",
            "observation_dates",
            "trigger_dates",
        ),
    )
    if not observation_schedule:
        raise ValueError(
            "Semantic nth-to-default request requires a maturity or trigger schedule."
        )
    reference_entities = _extract_reference_entities(text, term_sheet)
    if len(reference_entities) < 2:
        raise ValueError(
            "Semantic nth-to-default request requires at least two reference entities."
        )
    return make_nth_to_default_contract(
        description=description,
        observation_schedule=observation_schedule,
        reference_entities=reference_entities,
        reference_weights=_extract_reference_weights(text, term_sheet),
        trigger_rank=_extract_trigger_rank(text, term_sheet),
        credit_spread=_extract_credit_spread(text, term_sheet),
    )


def _draft_credit_default_swap_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract:
    """Draft a single-name CDS contract from request text."""
    del instrument_type
    observation_schedule = _split_supported_dates(
        text,
        term_sheet,
        parameter_keys=(
            "premium_schedule",
            "premium_dates",
            "observation_schedule",
            "observation_dates",
            "maturity_date",
            "end_date",
            "expiry_date",
        ),
    )
    if not observation_schedule:
        raise ValueError(
            "Semantic credit default swap request requires a premium or maturity schedule."
        )
    reference_entities = _extract_primary_underlier(text, term_sheet)
    return make_credit_default_swap_contract(
        description=description,
        observation_schedule=observation_schedule,
        preferred_method="monte_carlo" if "hazard rate mc" in text.lower() else "analytical",
        reference_entities=reference_entities,
    )


def _build_semantic_draft_rules() -> tuple[SemanticDraftRule, ...]:
    """Return the ordered semantic drafting rules."""
    return (
        SemanticDraftRule(
            name="ranked_observation_basket",
            matcher=lambda text, instrument_type: _looks_like_ranked_observation_basket_request(text),
            builder=_draft_ranked_observation_basket_contract,
        ),
        SemanticDraftRule(
            name="quanto_option",
            matcher=_looks_like_quanto_option_request,
            builder=_draft_quanto_option_contract,
        ),
        SemanticDraftRule(
            name="range_accrual",
            matcher=_looks_like_range_accrual_request,
            builder=_draft_range_accrual_contract,
        ),
        SemanticDraftRule(
            name="callable_bond",
            matcher=_looks_like_callable_bond_request,
            builder=_draft_callable_bond_contract,
        ),
        SemanticDraftRule(
            name="vanilla_option",
            matcher=_looks_like_vanilla_option_request,
            builder=_draft_vanilla_option_contract,
        ),
        SemanticDraftRule(
            name="rate_style_swaption",
            matcher=_looks_like_rate_style_swaption_request,
            builder=_draft_rate_style_swaption_contract,
        ),
        SemanticDraftRule(
            name="period_rate_option_strip",
            matcher=_looks_like_rate_cap_floor_request,
            builder=_draft_period_rate_option_strip_contract,
        ),
        SemanticDraftRule(
            name="credit_basket_tranche",
            matcher=_looks_like_cdo_tranche_request,
            builder=_draft_credit_basket_tranche_contract,
        ),
        SemanticDraftRule(
            name="nth_to_default",
            matcher=_looks_like_nth_to_default_request,
            builder=_draft_nth_to_default_contract,
        ),
        SemanticDraftRule(
            name="credit_default_swap",
            matcher=_looks_like_credit_default_swap_request,
            builder=_draft_credit_default_swap_contract,
        ),
    )


_SEMANTIC_DRAFT_RULES = _build_semantic_draft_rules()


def registered_semantic_draft_rule_names() -> tuple[str, ...]:
    """Return the ordered semantic-contract draft rule names."""
    return tuple(rule.name for rule in _SEMANTIC_DRAFT_RULES)


def _draft_shape_contract(
    text: str,
    description: str,
    instrument_type: str | None,
    term_sheet,
) -> SemanticContract | None:
    """Draft one generic shape-driven semantic contract, if recognized."""
    for rule in _SEMANTIC_DRAFT_RULES:
        if rule.matcher(text, instrument_type):
            return rule.builder(text, description, instrument_type, term_sheet)
    return None
