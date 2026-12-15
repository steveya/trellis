"""Helpers for running pricing tasks without an LLM and benchmarking results.

Loads task definitions from the active pricing-task manifests, resolves their
generated payoff modules, and runs them against market data to measure
correctness and timing.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import sys
from dataclasses import MISSING, dataclass, fields, is_dataclass, replace
from datetime import date, datetime, timedelta
from importlib import import_module
from pathlib import Path
from statistics import mean, median
from time import perf_counter, time
from types import SimpleNamespace
from typing import Any, Callable, Mapping, Sequence, get_args, get_origin

_log = logging.getLogger(__name__)

from trellis.agent.executor import (
    _make_test_payoff,
    _resolve_runtime_spec_schema,
    _try_import_existing,
)
from trellis.agent.benchmark_contracts import (
    benchmark_preferred_method,
    benchmark_request_description,
    benchmark_spec_overrides as benchmark_contract_spec_overrides,
    canonical_benchmark_instrument_type,
)
from trellis.agent.benchmark_greek_fallback import compute_bump_and_reprice_greeks
from trellis.agent.computational_problem_ir import classify_stochastic_vol_task
from trellis.agent.comparison_target_contracts import (
    ComparisonTargetContract,
    comparison_target_contracts_compatible,
    comparison_target_execution_identity,
    declared_comparison_target_contract,
)
from trellis.agent.financepy_parity import align_market_state_for_financepy_parity
from trellis.agent.generation_policy import (
    ArtifactOrigin,
    GenerationPolicy,
    GenerationPolicyError,
    generation_evidence_from_result,
    normalize_generation_policy,
    validate_generation_policy_request,
)
from trellis.agent.instrument_identity import (
    InstrumentIdentityResolution,
    normalize_instrument_type,
    resolve_authoritative_instrument_type,
    resolve_instrument_identity,
)
from trellis.agent.intra_run_learning import (
    KnowledgePatchCandidate,
    RecoveryMode,
    build_knowledge_patch_candidate,
    normalize_recovery_mode,
)
from trellis.agent.market_scenarios import (
    construct_market_state_for_scenario,
    market_scenario_contract_from_task,
)
from trellis.agent.knowledge.methods import is_known_method, normalize_method
from trellis.agent.planner import FieldDef, SpecSchema
from trellis.agent.planner import plan_build
from trellis.agent.platform_requests import compile_build_request
from trellis.agent.post_build_policy import (
    artifact_policy_for_build,
    determine_post_build_learning_policy,
)
from trellis.agent.quant import select_pricing_method
from trellis.agent.task_manifests import (
    FRAMEWORK_TASKS_MANIFEST,
    filter_loaded_tasks,
    load_framework_tasks as load_framework_task_manifest,
    load_negative_tasks as load_negative_task_manifest,
    load_pricing_tasks as load_pricing_task_manifests,
)
from trellis.agent.task_manifest_validation import assert_executable_task_disposition
from trellis.models.credit_index_option import CreditIndexOptionSpec
from trellis.models.local_vol_option import LocalVolVanillaOptionSpec


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTLEMENT = date(2024, 11, 15)
_MARKET_SELECTION_KEYS = (
    "discount_curve",
    "forecast_curve",
    "vol_surface",
    "credit_curve",
    "fx_rate",
    "state_space",
    "underlier_spot",
    "local_vol_surface",
    "jump_parameters",
    "model_parameters",
)
_GENERIC_TITLE_STOPWORDS = {
    "a",
    "across",
    "and",
    "build",
    "for",
    "maturities",
    "option",
    "pricer",
    "puts",
    "the",
    "via",
    "vs",
}
_SKIP_TASK_DIAGNOSIS_PERSIST_ENV = "TRELLIS_SKIP_TASK_DIAGNOSIS_PERSIST"
_SKIP_POST_BUILD_REFLECTION_ENV = "TRELLIS_SKIP_POST_BUILD_REFLECTION"
_SKIP_POST_BUILD_CONSOLIDATION_ENV = "TRELLIS_SKIP_POST_BUILD_CONSOLIDATION"
_LLM_WAIT_LOG_PATH_ENV = "TRELLIS_LLM_WAIT_LOG_PATH"


def _env_flag(name: str) -> bool:
    """Parse a boolean-like environment flag."""
    raw = os.environ.get(name, "")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _runtime_bisection_controls() -> dict[str, Any]:
    """Return active runtime bisection flags for diagnostics."""
    controls: dict[str, Any] = {
        "skip_post_build_reflection": _env_flag(_SKIP_POST_BUILD_REFLECTION_ENV),
        "skip_post_build_consolidation": _env_flag(_SKIP_POST_BUILD_CONSOLIDATION_ENV),
        "skip_task_diagnosis_persist": _env_flag(_SKIP_TASK_DIAGNOSIS_PERSIST_ENV),
    }
    wait_log_path = os.environ.get(_LLM_WAIT_LOG_PATH_ENV, "").strip()
    if wait_log_path:
        controls["llm_wait_log_path"] = wait_log_path
    return controls


def _selected_curve_names_from_market_state(market_state) -> dict[str, str]:
    """Return resolved curve-name provenance from a compiled market state."""
    names = getattr(market_state, "selected_curve_names", None)
    if not isinstance(names, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in names.items()
        if value is not None
    }


def _compact_market_parameter_source_entry(
    source_name: str,
    source_spec: Mapping[str, Any],
    *,
    bootstrap_inputs: Mapping[str, Any],
) -> dict[str, Any]:
    """Return one compact trace entry for a named market-parameter source."""
    parameter_keys = sorted(
        str(key)
        for key in dict(source_spec.get("parameters") or {}).keys()
        if str(key).strip()
    )
    entry: dict[str, Any] = {
        "source_kind": str(source_spec.get("source_kind") or "").strip(),
        "source_ref": str(source_spec.get("source_ref") or "").strip(),
        "parameter_keys": parameter_keys,
    }

    source_kind = entry["source_kind"]
    if source_kind == "bootstrap":
        source_bootstrap = dict(
            dict(bootstrap_inputs.get("model_parameters") or {}).get(source_name) or {}
        )
        entries = tuple(source_bootstrap.get("entries") or ())
        entry["details"] = {
            "entry_count": len(entries),
            "entries": [
                {
                    key: value
                    for key, value in dict(item).items()
                    if key in {"parameter", "curve_family", "curve_name", "measure"}
                }
                for item in entries
                if isinstance(item, Mapping)
            ],
        }
    elif source_kind == "empirical":
        outputs = dict(source_spec.get("empirical_outputs") or {})
        entry["details"] = {
            "outputs": {
                name: {
                    key: value
                    for key, value in dict(payload).items()
                    if key in {"measure", "estimator", "sample_size", "series_names", "source_paths", "window"}
                }
                for name, payload in outputs.items()
                if isinstance(payload, Mapping)
            },
        }
    elif source_kind == "calibration":
        calibration_source = dict(source_spec.get("calibration_source") or {})
        calibration_result = dict(source_spec.get("calibration_result") or {})
        calibration_target = dict(calibration_result.get("calibration_target") or {})
        quote_map = dict(calibration_target.get("quote_map") or {})
        fit_diagnostics = dict(calibration_result.get("fit_diagnostics") or {})
        entry["details"] = {
            "workflow": calibration_source.get("workflow"),
            "target_kind": calibration_target.get("source_kind") or calibration_target.get("target_kind"),
            "surface_name": calibration_target.get("surface_name"),
            "quote_family": quote_map.get("quote_family"),
            "quote_convention": quote_map.get("convention"),
            "quote_subject": quote_map.get("quote_subject"),
            "quote_unit": quote_map.get("quote_unit"),
            "point_count": fit_diagnostics.get("point_count"),
        }
    return entry


def _synthetic_market_parameter_trace(
    market_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Return a compact selected-parameter trace for synthetic mock/proving inputs."""
    provenance = dict(market_context.get("provenance") or {})
    selected_name = str(
        dict(market_context.get("selected_components") or {}).get("model_parameters") or ""
    ).strip()
    if not selected_name:
        return {}

    prior_parameters = dict(provenance.get("prior_parameters") or {})
    generation_contract = dict(prior_parameters.get("synthetic_generation_contract") or {})
    model_consistency_contract = dict(prior_parameters.get("model_consistency_contract") or {})
    model_pack = dict(dict(generation_contract.get("model_packs") or {}).get("volatility") or {})
    model_parameter_sets = dict(model_pack.get("model_parameter_sets") or {})
    selected_pack = dict(model_parameter_sets.get(selected_name) or {})
    if not selected_pack:
        return {}

    details: dict[str, Any] = {
        "prior_family": provenance.get("prior_family"),
        "prior_seed": provenance.get("prior_seed"),
        "synthetic_generation_contract_version": generation_contract.get("version"),
    }
    if model_consistency_contract:
        details["model_consistency_contract_version"] = model_consistency_contract.get("version")
    return {
        "selected_parameter_set": selected_name,
        "selected_source_kind": "synthetic_prior",
        "sources": {
            selected_name: {
                "source_kind": "synthetic_prior",
                "source_ref": str(provenance.get("source_ref") or "").strip(),
                "parameter_keys": sorted(str(key) for key in selected_pack.keys()),
                "details": details,
            }
        },
    }


def _market_parameter_trace_summary(
    market_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Return a stable trace/report summary for selected market-parameter sources."""
    provenance = dict(market_context.get("provenance") or {})
    source_specs = dict(provenance.get("market_parameter_sources") or {})
    bootstrap_inputs = dict(provenance.get("bootstrap_inputs") or {})
    selected_name = str(
        dict(market_context.get("selected_components") or {}).get("model_parameters") or ""
    ).strip()

    if source_specs:
        sources = {
            source_name: _compact_market_parameter_source_entry(
                source_name,
                dict(source_spec),
                bootstrap_inputs=bootstrap_inputs,
            )
            for source_name, source_spec in source_specs.items()
            if isinstance(source_spec, Mapping)
        }
        summary: dict[str, Any] = {
            "selected_parameter_set": selected_name or None,
            "sources": sources,
        }
        if selected_name and selected_name in sources:
            summary["selected_source_kind"] = sources[selected_name].get("source_kind")
        return summary

    return _synthetic_market_parameter_trace(market_context)


def _task_requires_credit_curve(task: dict) -> bool:
    """Return True when the task contract needs a credit curve to be usable."""
    construct_methods = set(_task_construct_methods(task))
    if "credit" in construct_methods:
        return True
    if task_to_instrument_type(task) in {"nth_to_default", "credit_loss_distribution"}:
        return True
    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    ).lower()
    return "cds" in title


def _inject_default_credit_curve_for_task(task: dict, market_state):
    """Attach a default credit curve when the task contract requires one."""
    if getattr(market_state, "credit_curve", None) is not None:
        return market_state
    if not _task_requires_credit_curve(task):
        return market_state

    from trellis.curves.credit_curve import CreditCurve

    selected_curve_names = dict(getattr(market_state, "selected_curve_names", None) or {})
    selected_curve_names["credit_curve"] = "default_flat_credit_curve_2pct"
    market_provenance = dict(getattr(market_state, "market_provenance", None) or {})
    market_provenance["credit_curve"] = {
        "source": "runtime_default",
        "hazard_rate": 0.02,
        "reason": "credit task without explicit market spec",
    }
    return replace(
        market_state,
        credit_curve=CreditCurve.flat(0.02),
        selected_curve_names=selected_curve_names,
        market_provenance=market_provenance,
    )


@dataclass(frozen=True)
class PreparedTask:
    """A task that can be priced without an LLM because its payoff module already exists."""

    task_id: str
    title: str
    description: str
    instrument_type: str
    requirements: set[str]
    payoff_cls: type
    spec_schema: object
    compiled_request: object | None = None


@dataclass(frozen=True)
class ComparisonBuildTarget:
    """One pricing method to build and evaluate when a task compares multiple methods side by side."""

    contract: ComparisonTargetContract
    is_reference: bool = False
    relation: str | None = None

    @property
    def target_id(self) -> str:
        return self.contract.target_id

    @property
    def preferred_method(self) -> str:
        return self.contract.method


@dataclass(frozen=True)
class TaskContractError(ValueError):
    """Raised when a task definition is incompatible with the automated pricing runner."""

    code: str
    message: str
    explanation: str
    suggestion: str | None = None

    def __str__(self) -> str:
        parts = [self.message, self.explanation]
        if self.suggestion:
            parts.append(f"Suggested action: {self.suggestion}")
        return " ".join(part.strip() for part in parts if part and part.strip())


@dataclass(frozen=True)
class ExpectedTaskHonestBlock(Exception):
    """Raised when a sparse task row is intentionally certified as non-priceable."""

    details: dict[str, Any]


_FALLBACK_AGENT_MODULES: dict[str, tuple[str, str]] = {
    "american_option": ("trellis.instruments._agent.americanputpayoff", "AmericanOptionPayoff"),
    "american_put": ("trellis.instruments._agent.americanputpayoff", "AmericanOptionPayoff"),
}

_GENERIC_FALLBACK_AGENT_MODULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        ("fft vs cos", "gbm calls/puts"),
        "trellis.instruments._agent.fftvscos",
        "FFTvsCOSPricer",
    ),
)


def _proof_comparison_binding(
    target_id: str,
    method: str,
    **contract_fields: Any,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Declare proof-artifact identity independently from a task request."""
    contract = ComparisonTargetContract(
        target_id=target_id,
        method=method,
        resolution_source="deterministic_proof_artifact",
        explicit=True,
        **contract_fields,
    )
    return {target_id: {"target_contract": contract.to_payload()}}


def _proof_american_lsm_binding(
    target_id: str,
    method: str,
    **contract_fields: Any,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Declare the common semantic axes of the American LSM proof artifacts."""
    return _proof_comparison_binding(
        target_id,
        method,
        route_family="exercise",
        payoff_family="vanilla_option",
        exercise_style="american",
        model_family="equity_diffusion",
        observation_style="exercise_schedule",
        **contract_fields,
    )


@dataclass(frozen=True)
class ProofAmericanLSMBasisSpec:
    """Internal proof-task spec for American equity put LSM basis comparisons."""

    notional: float = 1.0
    spot: float = 100.0
    strike: float = 100.0
    expiry_date: date = date(2025, 11, 15)
    n_paths: int = 32768
    n_steps: int = 64
    seed: int = 42
    tree_steps: int = 2000
    volatility: float | None = None


class _ProofAmericanLSMBasePayoff:
    """American equity option proof adapter using public LSM basis primitives."""

    basis_name = "laguerre"

    def __init__(self, spec: ProofAmericanLSMBasisSpec):
        self._spec = spec

    @property
    def spec(self) -> ProofAmericanLSMBasisSpec:
        return self._spec

    @property
    def requirements(self) -> set[str]:
        return {"black_vol_surface", "discount_curve"}

    def evaluate(self, market_state) -> float:
        import numpy as raw_np

        from trellis.core.date_utils import year_fraction
        from trellis.models.monte_carlo.discretization import exact_simulation
        from trellis.models.monte_carlo.lsm import longstaff_schwartz
        from trellis.models.monte_carlo.schemes import BASIS_REGISTRY
        from trellis.models.processes.gbm import GBM

        spec = self._spec
        maturity = year_fraction(market_state.settlement, spec.expiry_date)
        if maturity <= 0:
            return spec.notional * max(spec.strike - spec.spot, 0.0)

        discount_curve = getattr(market_state, "discount", None)
        vol_surface = getattr(market_state, "vol_surface", None)
        rate = float(discount_curve.zero_rate(maturity)) if discount_curve is not None else 0.0
        if spec.volatility is not None:
            volatility = float(spec.volatility)
        elif vol_surface is not None:
            volatility = float(vol_surface.black_vol(maturity, spec.strike))
        else:
            volatility = 0.20

        process = GBM(mu=rate, sigma=volatility)
        rng = raw_np.random.default_rng(int(spec.seed))
        paths = exact_simulation(
            process,
            float(spec.spot),
            maturity,
            int(spec.n_steps),
            int(spec.n_paths),
            rng,
        )
        dt = maturity / int(spec.n_steps)
        exercise_steps = list(range(1, int(spec.n_steps) + 1))
        basis_cls = BASIS_REGISTRY[self.basis_name]
        basis = basis_cls()

        def payoff_fn(spots):
            return raw_np.maximum(float(spec.strike) - spots, 0.0)

        price = longstaff_schwartz(
            paths,
            exercise_steps,
            payoff_fn,
            discount_rate=rate,
            dt=dt,
            basis_fn=basis,
        )
        return float(spec.notional) * float(price)


class ProofAmericanLSMPolynomialPayoff(_ProofAmericanLSMBasePayoff):
    """American equity option proof adapter using a polynomial LSM basis."""

    basis_name = "polynomial"
    __trellis_comparison_bindings__ = _proof_american_lsm_binding(
        "polynomial",
        "monte_carlo",
        route_id="exercise_monte_carlo",
        variant_parameters={"regression_basis": "polynomial"},
        validation_bundle_id="monte_carlo:american_option",
    )


class ProofAmericanLSMLaguerrePayoff(_ProofAmericanLSMBasePayoff):
    """American equity option proof adapter using a Laguerre LSM basis."""

    basis_name = "laguerre"
    __trellis_comparison_bindings__ = _proof_american_lsm_binding(
        "laguerre",
        "monte_carlo",
        route_id="exercise_monte_carlo",
        variant_parameters={"regression_basis": "laguerre"},
        validation_bundle_id="monte_carlo:american_option",
    )


class ProofAmericanLSMHermitePayoff(_ProofAmericanLSMBasePayoff):
    """American equity option proof adapter using a Hermite LSM basis."""

    basis_name = "hermite"
    __trellis_comparison_bindings__ = _proof_american_lsm_binding(
        "hermite",
        "monte_carlo",
        route_id="exercise_monte_carlo",
        variant_parameters={"regression_basis": "hermite"},
        validation_bundle_id="monte_carlo:american_option",
    )


class ProofAmericanLSMChebyshevPayoff(_ProofAmericanLSMBasePayoff):
    """American equity option proof adapter using a Chebyshev LSM basis."""

    basis_name = "chebyshev"
    __trellis_comparison_bindings__ = _proof_american_lsm_binding(
        "chebyshev",
        "monte_carlo",
        route_id="exercise_monte_carlo",
        variant_parameters={"regression_basis": "chebyshev"},
        validation_bundle_id="monte_carlo:american_option",
    )


class ProofAmericanHighStepTreePayoff:
    """American equity option proof reference adapter using a high-step CRR tree."""

    __trellis_comparison_bindings__ = _proof_american_lsm_binding(
        "high_step_tree_2000",
        "rate_tree",
        route_id="exercise_lattice",
        variant_parameters={"tree_steps": 2000},
        spec_overrides={"tree_steps": 2000},
        validation_bundle_id="rate_tree:american_option",
    )

    def __init__(self, spec: ProofAmericanLSMBasisSpec):
        self._spec = spec

    @property
    def spec(self) -> ProofAmericanLSMBasisSpec:
        return self._spec

    @property
    def requirements(self) -> set[str]:
        return {"black_vol_surface", "discount_curve"}

    def evaluate(self, market_state) -> float:
        from trellis.core.date_utils import year_fraction
        from trellis.models.trees.backward_induction import backward_induction
        from trellis.models.trees.binomial import BinomialTree

        spec = self._spec
        maturity = year_fraction(market_state.settlement, spec.expiry_date)
        if maturity <= 0:
            return spec.notional * max(spec.strike - spec.spot, 0.0)

        discount_curve = getattr(market_state, "discount", None)
        vol_surface = getattr(market_state, "vol_surface", None)
        rate = float(discount_curve.zero_rate(maturity)) if discount_curve is not None else 0.0
        if spec.volatility is not None:
            volatility = float(spec.volatility)
        elif vol_surface is not None:
            volatility = float(vol_surface.black_vol(maturity, spec.strike))
        else:
            volatility = 0.20

        tree = BinomialTree.crr(
            float(spec.spot),
            maturity,
            int(spec.tree_steps),
            rate,
            volatility,
        )

        def payoff_at_node(step, node):
            return float(spec.notional) * max(float(spec.strike) - tree.value_at(step, node), 0.0)

        return float(
            backward_induction(
                tree,
                payoff_at_node,
                discount_rate=rate,
                exercise_type="american",
                exercise_value_fn=lambda step, node, current_tree: payoff_at_node(step, node),
            )
        )


@dataclass(frozen=True)
class ProofCounterpartyCVASpec:
    """Internal proof-task spec for bounded IRS CVA comparison targets."""

    notional: float = 1_000_000.0
    fixed_rate: float = 0.045
    maturity_years: int = 3
    rate_index: str = "USD-SOFR-3M"
    counterparty_hazard_rate: float = 0.02
    counterparty_recovery_rate: float = 0.40
    default_exposure_correlation: float = 0.35
    n_paths: int = 1024
    n_steps: int = 72
    seed: int = 52


class _ProofCounterpartyCVABasePayoff:
    """Counterparty proof adapter over the shared IRS exposure/xVA stack."""

    @property
    def requirements(self) -> set[str]:
        return {"discount_curve", "forward_curve", "credit_curve"}

    def __init__(self, spec: ProofCounterpartyCVASpec):
        self._spec = spec

    @property
    def spec(self) -> ProofCounterpartyCVASpec:
        return self._spec

    def _common_kwargs(self) -> dict[str, object]:
        spec = self._spec
        return {
            "notional": float(spec.notional),
            "fixed_rate": float(spec.fixed_rate),
            "maturity_years": int(spec.maturity_years),
            "rate_index": str(spec.rate_index),
            "counterparty_hazard_rate": float(spec.counterparty_hazard_rate),
            "counterparty_recovery_rate": float(spec.counterparty_recovery_rate),
            "n_paths": int(spec.n_paths),
            "n_steps": int(spec.n_steps),
            "seed": int(spec.seed),
        }


class ProofInterestRateSwapMCVAPayoff(_ProofCounterpartyCVABasePayoff):
    """CVA on interest rate swap: MC exposure simulation."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "mc_cva", "monte_carlo"
    )

    def evaluate(self, market_state) -> float:
        from trellis.analytics.counterparty import price_interest_rate_swap_cva_monte_carlo

        return float(price_interest_rate_swap_cva_monte_carlo(market_state, **self._common_kwargs()))


class ProofInterestRateSwapAnalyticalCVAApproxPayoff(_ProofCounterpartyCVABasePayoff):
    """CVA on interest rate swap: analytical flat-hazard EPE approximation."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "analytical_cva_approx", "analytical"
    )

    def evaluate(self, market_state) -> float:
        from trellis.analytics.counterparty import (
            price_interest_rate_swap_cva_analytical_approx,
        )

        return float(
            price_interest_rate_swap_cva_analytical_approx(
                market_state,
                **self._common_kwargs(),
            )
        )


class ProofInterestRateSwapIndependentCVAPayoff(_ProofCounterpartyCVABasePayoff):
    """Wrong-way risk reference target: independent default and exposure."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "independent_cva", "monte_carlo"
    )

    def evaluate(self, market_state) -> float:
        from trellis.analytics.counterparty import price_interest_rate_swap_independent_cva

        kwargs = self._common_kwargs()
        kwargs["seed"] = int(self._spec.seed) + 2
        return float(price_interest_rate_swap_independent_cva(market_state, **kwargs))


class ProofInterestRateSwapWrongWayCVAPayoff(_ProofCounterpartyCVABasePayoff):
    """Wrong-way risk target: default intensity increases with exposure."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "correlated_cva", "monte_carlo"
    )

    def evaluate(self, market_state) -> float:
        from trellis.analytics.counterparty import price_interest_rate_swap_wrong_way_cva

        kwargs = self._common_kwargs()
        kwargs["seed"] = int(self._spec.seed) + 2
        kwargs["default_exposure_correlation"] = float(self._spec.default_exposure_correlation)
        return float(price_interest_rate_swap_wrong_way_cva(market_state, **kwargs))


class _ProofCreditIndexOptionBasePayoff:
    """Credit-index proof adapter over bounded spread-option helpers."""

    @property
    def requirements(self) -> set[str]:
        return {"discount_curve"}

    def __init__(self, spec: CreditIndexOptionSpec):
        self._spec = spec

    @property
    def spec(self) -> CreditIndexOptionSpec:
        return self._spec


class ProofCreditIndexBlackOnSpreadPayoff(_ProofCreditIndexOptionBasePayoff):
    """Credit index option target: Black-76 on quoted forward spread."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "black_on_spread", "analytical"
    )

    def evaluate(self, market_state) -> float:
        from trellis.models.credit_index_option import (
            price_credit_index_option_black_on_spread,
        )

        return float(price_credit_index_option_black_on_spread(market_state, self._spec))


class ProofCreditIndexMonteCarloPayoff(_ProofCreditIndexOptionBasePayoff):
    """Credit index option target: antithetic lognormal spread MC."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "mc_credit_index", "monte_carlo"
    )

    def evaluate(self, market_state) -> float:
        from trellis.models.credit_index_option import price_credit_index_option_monte_carlo

        return float(
            price_credit_index_option_monte_carlo(
                market_state,
                self._spec,
                n_paths=65_536,
                seed=55,
            )
        )


class _ProofLocalVolBasePayoff:
    """Local-vol proof adapter over shared PDE and MC helpers."""

    @property
    def requirements(self) -> set[str]:
        return {"discount_curve", "local_vol_surface", "spot"}

    def __init__(self, spec: LocalVolVanillaOptionSpec):
        if spec.local_vol_surface is None:
            spec = replace(
                spec,
                local_vol_surface=_constant_local_vol_surface(spec.local_vol_level),
            )
        self._spec = spec

    @property
    def spec(self) -> LocalVolVanillaOptionSpec:
        return self._spec


class ProofLocalVolDupirePDEPayoff(_ProofLocalVolBasePayoff):
    """Local volatility target: Dupire-style one-dimensional PDE."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "dupire_pde", "pde_solver"
    )

    def evaluate(self, market_state) -> float:
        from trellis.models.local_vol_option import price_local_vol_option_pde

        return float(
            price_local_vol_option_pde(
                market_state,
                self._spec,
                n_x=161,
                n_t=180,
            )
        )


class ProofLocalVolMonteCarloPayoff(_ProofLocalVolBasePayoff):
    """Local volatility target: terminal vanilla local-vol MC."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "local_vol_mc", "monte_carlo"
    )

    def evaluate(self, market_state) -> float:
        from trellis.models.local_vol_option import price_local_vol_option_monte_carlo

        return float(
            price_local_vol_option_monte_carlo(
                market_state,
                self._spec,
                n_paths=80_000,
                n_steps=120,
                seed=59,
            )
        )


@dataclass(frozen=True)
class ProofHestonOptionSpec:
    """Internal proof-task spec for bounded vanilla Heston MC targets."""

    notional: float = 1.0
    spot: float = 100.0
    strike: float = 100.0
    maturity_years: float = 1.0
    option_type: str = "call"
    kappa: float = 2.0
    theta: float = 0.04
    xi: float = 0.30
    rho: float = -0.70
    v0: float = 0.04
    scheme: str = "heston_qe"
    n_paths: int = 4096
    n_steps: int = 64
    seed: int = 60


class ProofHestonMonteCarloPayoff:
    """Heston target: bounded terminal vanilla Monte Carlo."""

    __trellis_comparison_bindings__ = _proof_comparison_binding(
        "heston_mc", "monte_carlo"
    )

    @property
    def requirements(self) -> set[str]:
        return {"discount_curve", "model_parameters", "spot"}

    def __init__(self, spec: ProofHestonOptionSpec):
        self._spec = spec

    @property
    def spec(self) -> ProofHestonOptionSpec:
        return self._spec

    def evaluate(self, market_state) -> float:
        from trellis.models.monte_carlo.stochastic_vol import price_heston_option_monte_carlo

        return float(
            price_heston_option_monte_carlo(
                market_state,
                self._spec,
                scheme=self._spec.scheme,
                n_paths=self._spec.n_paths,
                n_steps=self._spec.n_steps,
                seed=self._spec.seed,
                parameter_set_name="heston_validation",
            )
        )


def _constant_local_vol_surface(level: float):
    """Return a vectorized flat local-vol surface for sparse proof rows."""
    import numpy as raw_np

    local_level = float(level)

    def surface(spot, _time):
        spot_array = raw_np.asarray(spot, dtype=float)
        if spot_array.ndim == 0:
            return local_level
        return raw_np.full(spot_array.shape, local_level, dtype=float)

    return surface


_PROOF_AMERICAN_LSM_TARGETS: dict[str, type] = {
    "polynomial": ProofAmericanLSMPolynomialPayoff,
    "laguerre": ProofAmericanLSMLaguerrePayoff,
    "hermite": ProofAmericanLSMHermitePayoff,
    "chebyshev": ProofAmericanLSMChebyshevPayoff,
    "high_step_tree_2000": ProofAmericanHighStepTreePayoff,
}

_PROOF_DETERMINISTIC_TARGETS: dict[str, dict[str, type]] = {
    "T52": {
        "mc_cva": ProofInterestRateSwapMCVAPayoff,
        "analytical_cva_approx": ProofInterestRateSwapAnalyticalCVAApproxPayoff,
    },
    "T54": {
        "correlated_cva": ProofInterestRateSwapWrongWayCVAPayoff,
        "independent_cva": ProofInterestRateSwapIndependentCVAPayoff,
    },
    "T55": {
        "black_on_spread": ProofCreditIndexBlackOnSpreadPayoff,
        "mc_credit_index": ProofCreditIndexMonteCarloPayoff,
    },
    "T59": {
        "dupire_pde": ProofLocalVolDupirePDEPayoff,
        "local_vol_mc": ProofLocalVolMonteCarloPayoff,
    },
    "T60": {
        "heston_mc": ProofHestonMonteCarloPayoff,
    },
}


def load_tasks(
    start_id: str | None = None,
    end_id: str | None = None,
    *,
    root: Path = ROOT,
    status: str | None = "pending",
) -> list[dict]:
    """Load priceable tasks across the active task corpora with legacy-compatible filters."""
    tasks = load_pricing_task_manifests(root=root)
    return filter_loaded_tasks(tasks, start_id, end_id, status=status)


def load_framework_tasks(
    start_id: str | None = None,
    end_id: str | None = None,
    *,
    root: Path = ROOT,
    status: str | None = "pending",
) -> list[dict]:
    """Load framework/meta tasks from ``FRAMEWORK_TASKS.yaml``."""
    tasks = load_framework_task_manifest(root=root)
    return filter_loaded_tasks(tasks, start_id, end_id, status=status)


def load_negative_tasks(
    start_id: str | None = None,
    end_id: str | None = None,
    *,
    root: Path = ROOT,
    status: str | None = "pending",
) -> list[dict]:
    """Load clarification / honest-block tasks from the dedicated negative corpus."""
    tasks = load_negative_task_manifest(root=root)
    return filter_loaded_tasks(tasks, start_id, end_id, status=status)


def build_market_state():
    """Create a standard market state with broad capability coverage."""
    try:
        from trellis.data.resolver import resolve_market_snapshot

        snapshot = resolve_market_snapshot(as_of=DEFAULT_SETTLEMENT, source="mock")
        return snapshot.to_market_state(settlement=DEFAULT_SETTLEMENT)
    except Exception:
        from trellis.core.market_state import MarketState
        from trellis.curves.yield_curve import YieldCurve
        from trellis.models.vol_surface import FlatVol

        settle = DEFAULT_SETTLEMENT
        return MarketState(
            as_of=settle,
            settlement=settle,
            discount=YieldCurve.flat(0.05, max_tenor=31.0),
            vol_surface=FlatVol(0.20),
        )


def _apply_task_market_scenario(task: Mapping[str, Any], market_state):
    """Apply one normalized market-scenario contract onto a MarketState."""
    contract = market_scenario_contract_from_task(task, root=ROOT)
    if contract is None:
        return market_state, {}
    scenario_market_state, metadata = construct_market_state_for_scenario(
        contract,
        market_state,
        task_id=str(task.get("id") or ""),
    )
    aligned_market_state, alignment_metadata = align_market_state_for_financepy_parity(
        task,
        scenario_market_state,
        root=ROOT,
    )
    if alignment_metadata:
        metadata = {**dict(metadata), **dict(alignment_metadata)}
    return aligned_market_state, metadata


def benchmark_spec_overrides(task: Mapping[str, Any]) -> dict[str, Any]:
    """Return generic spec overrides implied by one benchmark contract.

    This is task-program level behavior for the benchmark corpora, not
    task-specific patching. The goal is to instantiate the same contract that
    the parity task declares rather than the repo's generic smoke-test defaults.
    """
    return benchmark_contract_spec_overrides(task, root=ROOT)


def _materialize_task_comparison_regime(task: dict, market_state):
    """Attach one bounded task-level comparison regime to the runtime market state."""
    comparison_spec = task.get("comparison_regime")
    if not isinstance(comparison_spec, Mapping):
        return market_state

    family = str(
        comparison_spec.get("family")
        or comparison_spec.get("regime_family")
        or comparison_spec.get("kind")
        or ""
    ).strip().lower()
    if family not in {"short_rate", "interest_rate", "rates"}:
        return market_state

    from trellis.models.resolution.short_rate_claims import ShortRateComparisonRegime

    regime = ShortRateComparisonRegime.from_task_spec(comparison_spec)
    market_provenance = dict(getattr(market_state, "market_provenance", None) or {})
    market_provenance["comparison_regime"] = regime.to_payload()

    model_parameter_sets = dict(getattr(market_state, "model_parameter_sets", None) or {})
    model_parameter_sets[regime.regime_name] = {
        "model_family": "short_rate_comparison",
        "regime_name": regime.regime_name,
        "flat_discount_rate": float(regime.flat_discount_rate),
        "flat_sigma": float(regime.flat_sigma),
        "hull_white_mean_reversion": float(regime.hull_white_mean_reversion),
        "ho_lee_mean_reversion": float(regime.ho_lee_mean_reversion),
        "source_kind": regime.source_kind,
    }
    model_parameter_sets[f"{regime.regime_name}:hull_white"] = {
        "model_family": "hull_white",
        "mean_reversion": float(regime.hull_white_mean_reversion),
        "sigma": float(regime.flat_sigma),
        "parameter_set_name": f"{regime.regime_name}:hull_white",
        "source_kind": regime.source_kind,
    }
    base_discount = getattr(market_state, "discount", None)
    max_tenor = getattr(base_discount, "max_tenor", None)
    if max_tenor is None:
        max_tenor = 31.0

    return replace(
        market_state,
        discount=regime.build_discount_curve(max_tenor=float(max_tenor)),
        vol_surface=regime.build_vol_surface(),
        model_parameter_sets=model_parameter_sets or None,
        market_provenance=market_provenance,
    )


def build_market_snapshot_for_task(task: dict):
    """Resolve a market snapshot for a task-level market spec, if present."""
    market_spec = task.get("market") or {}
    if not market_spec:
        return None

    from trellis.data.resolver import resolve_market_snapshot

    return resolve_market_snapshot(
        as_of=market_spec.get("as_of", DEFAULT_SETTLEMENT),
        source=market_spec.get("source", "mock"),
    )


def build_market_state_for_task(task: dict, fallback_market_state=None):
    """Resolve a task-specific MarketState plus provenance/context metadata."""
    snapshot = build_market_snapshot_for_task(task)
    if snapshot is None:
        market_state = fallback_market_state if fallback_market_state is not None else build_market_state()
        market_state, overlay_metadata = _apply_task_market_scenario(task, market_state)
        market_state = _inject_default_credit_curve_for_task(task, market_state)
        market_state = _materialize_task_comparison_regime(task, market_state)
        selected_curve_names = _selected_curve_names_from_market_state(market_state)
        market_provenance = dict(getattr(market_state, "market_provenance", None) or {})
        market_context = {
            "source": "default",
            "as_of": getattr(market_state, "as_of", None).isoformat() if getattr(market_state, "as_of", None) else None,
            "selected_components": {},
            "selected_curve_names": selected_curve_names,
            "available_capabilities": sorted(getattr(market_state, "available_capabilities", ())),
            "metadata": dict(overlay_metadata),
            "provenance": market_provenance,
        }
        market_parameter_trace = _market_parameter_trace_summary(market_context)
        if market_parameter_trace:
            market_context["market_parameter_trace"] = market_parameter_trace
        return market_state, market_context

    market_spec = task.get("market") or {}
    selected_components = {
        key: market_spec[key]
        for key in _MARKET_SELECTION_KEYS
        if market_spec.get(key) is not None
    }

    scenario_contract = market_scenario_contract_from_task(task, root=ROOT)
    scenario_constructs_market = (
        scenario_contract is not None
        and scenario_contract.constructor_kind != "request_only"
    )

    def snapshot_component(name: str) -> str | None:
        if scenario_constructs_market:
            return None
        return selected_components.get(name)

    market_state = snapshot.to_market_state(
        settlement=DEFAULT_SETTLEMENT,
        discount_curve=snapshot_component("discount_curve"),
        forecast_curve=snapshot_component("forecast_curve"),
        vol_surface=snapshot_component("vol_surface"),
        credit_curve=snapshot_component("credit_curve"),
        fx_rate=snapshot_component("fx_rate"),
        state_space=snapshot_component("state_space"),
        underlier_spot=snapshot_component("underlier_spot"),
        local_vol_surface=snapshot_component("local_vol_surface"),
        jump_parameters=snapshot_component("jump_parameters"),
        model_parameters=snapshot_component("model_parameters"),
    )
    market_state, overlay_metadata = _apply_task_market_scenario(task, market_state)
    had_credit_curve_before = getattr(market_state, "credit_curve", None) is not None
    market_state = _inject_default_credit_curve_for_task(task, market_state)
    market_state = _materialize_task_comparison_regime(task, market_state)
    selected_curve_names = _selected_curve_names_from_market_state(market_state)
    # Add credit_curve to selected_components only when it was runtime-injected for
    # this task (i.e. the task is a credit task and the snapshot had no credit_curve).
    # When the snapshot already had a credit_curve it is part of the snapshot's
    # ambient capabilities, not a task-specific selection.
    if not had_credit_curve_before and getattr(market_state, "credit_curve", None) is not None:
        selected_components["credit_curve"] = market_state.credit_curve
    market_provenance = dict(
        getattr(market_state, "market_provenance", None) or getattr(snapshot, "provenance", None) or {}
    )

    market_context = {
        "source": snapshot.source,
        "as_of": snapshot.as_of.isoformat(),
        "selected_components": selected_components,
        "selected_curve_names": selected_curve_names,
        "available_capabilities": sorted(market_state.available_capabilities),
        "metadata": {**dict(snapshot.metadata), **dict(overlay_metadata)},
        "provenance": market_provenance,
    }
    market_parameter_trace = _market_parameter_trace_summary(market_context)
    if market_parameter_trace:
        market_context["market_parameter_trace"] = market_parameter_trace
    _validate_task_market_assertions(task, market_context)
    return market_state, market_context


def task_to_description(task: dict) -> str:
    """Convert a pricing-task entry into a pricing-build request string."""
    benchmark_description = benchmark_request_description(task, root=ROOT)
    if benchmark_description:
        return benchmark_description
    description = f"Build a pricer for: {task['title']}"
    extra = str(task.get("description") or "").strip()
    if extra:
        return f"{description}\n\n{extra}"
    return description


def _bootstrap_ranked_observation_basket_description(task: dict) -> str | None:
    """Return the canonical proving-case prompt for sparse basket tasks."""
    if str(task.get("description") or "").strip():
        return None

    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    ).lower()
    if not any(
        cue in title
        for cue in (
            "himalaya",
            "ranked observation basket",
            "ranked observation",
            "remaining constituents",
        )
    ):
        return None

    return (
        "Build a pricer for: Himalaya ranked observation basket\n\n"
        "AAPL, MSFT, and NVDA with observation dates 2025-01-15, "
        "2025-02-15, 2025-03-15. At each observation choose the best "
        "performer among remaining constituents, remove it, lock the "
        "simple return, and settle the average locked returns at maturity."
    )


def _bootstrap_callable_bond_description(task: dict) -> str | None:
    """Return a canonical callable-bond prompt for title-only proof tasks."""
    if str(task.get("expected_outcome") or "").strip() == "honest_block":
        return None
    if str(task.get("description") or "").strip():
        return None

    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    ).lower()
    if "callable bond" not in title:
        return None

    return (
        "Build a pricer for: Callable bond with a Bermudan issuer call schedule\n\n"
        "USD fixed-rate bond with face 100, 5% semi-annual coupon, start date "
        "2025-01-15, issuer call dates 2028-01-15, 2030-01-15, and "
        "2032-01-15 at par, and maturity 2035-01-15."
    )


def _bootstrap_rate_cap_floor_description(task: dict) -> str | None:
    """Return a canonical cap/floor proving prompt for sparse strip tasks."""
    if str(task.get("description") or "").strip():
        return None

    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    ).lower()
    if "cap/floor" not in title:
        return None
    if "black caplet stack" not in title or "mc rate simulation" not in title:
        return None

    return (
        "Build a pricer for: USD SOFR cap priced as a Black caplet strip versus forward-rate Monte Carlo\n\n"
        "Notional: 1000000. Instrument: cap. Strike: 4%. Start date: 2025-02-15. "
        "End date: 2030-02-15. Frequency: quarterly. Day count: Act/360. "
        "Rate index: USD-SOFR-3M. Discount curve: USD OIS. Forecast curve: "
        "USD-SOFR-3M. Black volatility surface: usd_rates_smile. "
        "Monte Carlo comparison regime: simulate the caplet strip under the same "
        "Black forward-rate volatility surface used by the analytical reference."
    )


def _bootstrap_rainbow_basket_description(task: dict) -> str | None:
    """Return the canonical proving-case prompt for sparse rainbow basket tasks."""
    if str(task.get("description") or "").strip():
        return None

    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    ).lower()
    if "rainbow option" not in title:
        return None
    if "best-of-two" not in title or "stulz formula" not in title or "vs mc" not in title:
        return None

    return (
        "Build a pricer for: Rainbow option (best-of-two) on SPX and NDX\n\n"
        "Notional: 10. Underliers: SPX,NDX. Spots: 100.0,95.0. Strike: 100. "
        "Expiry date: 2025-11-15. Correlation: 1.0,0.35;0.35,1.0. "
        "Basket style: best_of. Option type: call. Dividend yields: 0.0,0.0."
    )


def _bootstrap_rate_style_swaption_description(task: dict) -> str | None:
    """Return the canonical proving-case prompt for sparse European swaption tasks."""
    if str(task.get("description") or "").strip():
        return None

    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    ).lower()
    if "european swaption" not in title:
        return None
    if not all(cue in title for cue in ("black76", "hw tree", "hw mc")):
        return None

    return (
        "Build a pricer for: European payer swaption\n\n"
        "Expiry: 2025-11-15. Underlying: 5Y fixed-for-float interest rate swap. "
        "Strike (fixed rate): 3%. Fixed leg: semi-annual, 30/360. Float leg: "
        "quarterly 3M SOFR, Act/360. Use the USD OIS curve for discounting and "
        "the SOFR-3M forecast curve for forward rate projection. "
        "Hull-White model: mean reversion a=0.05, vol sigma=0.01."
    )


def _effective_task_description(task: dict) -> str:
    """Return the task description after applying any canonical bootstrap prompt."""
    description = (
        benchmark_request_description(task, root=ROOT)
        or _bootstrap_ranked_observation_basket_description(task)
        or _bootstrap_callable_bond_description(task)
        or _bootstrap_rainbow_basket_description(task)
        or _bootstrap_rate_cap_floor_description(task)
        or _bootstrap_rate_style_swaption_description(task)
        or task_to_description(task)
    )
    context_lines: list[str] = []

    construct_methods = _task_construct_methods(task)
    if construct_methods:
        context_lines.append(f"Construct methods: {', '.join(construct_methods)}")

    comparison_targets = _task_comparison_targets(task, construct_methods)
    if comparison_targets:
        target_lines: list[str] = []
        for target in comparison_targets:
            if target.preferred_method:
                target_lines.append(f"{target.target_id} ({target.preferred_method})")
            else:
                target_lines.append(target.target_id)
        context_lines.append(f"Comparison targets: {', '.join(target_lines)}")

    cross_validate = task.get("cross_validate") or {}
    internal_targets = [str(target) for target in (cross_validate.get("internal") or ())]
    analytical_target = cross_validate.get("analytical")
    external_targets = [str(target) for target in (cross_validate.get("external") or ())]
    if internal_targets or analytical_target or external_targets:
        context_lines.append("Cross-validation harness:")
        if internal_targets:
            context_lines.append(f"  internal targets: {', '.join(internal_targets)}")
        if analytical_target:
            context_lines.append(f"  analytical benchmark: {analytical_target}")
        if external_targets:
            context_lines.append(f"  external targets: {', '.join(external_targets)}")

    new_component = str(task.get("new_component") or "").strip()
    if new_component:
        context_lines.append(f"New component: {new_component}")

    if not context_lines:
        return description
    return f"{description}\n\n" + "\n".join(context_lines)


def task_to_instrument_type(task: dict) -> str | None:
    """Heuristically resolve the most likely instrument type for a task."""
    return task_to_instrument_identity(task).instrument_type


def task_to_instrument_identity(task: dict) -> InstrumentIdentityResolution:
    """Resolve task instrument identity and record where it came from."""
    benchmark_instrument_type = canonical_benchmark_instrument_type(task)
    if benchmark_instrument_type:
        contract_source = (
            "task.benchmark_contract"
            if isinstance(task.get("benchmark_contract"), Mapping)
            else "task.extension_contract"
        )
        return InstrumentIdentityResolution(
            instrument_type=benchmark_instrument_type,
            source=contract_source,
        )
    title = " ".join(
        part for part in (
            str(task.get("title") or ""),
            str(task.get("description") or ""),
        )
        if part
    )
    resolution = resolve_instrument_identity(
        title,
        explicit_instrument_type=task.get("instrument_type"),
        explicit_source="task.instrument_type",
        inferred_source="task.title_or_description",
    )
    if resolution.instrument_type is not None:
        return resolution

    target_hint = _task_instrument_identity_target_hint(task)
    if target_hint:
        return resolve_instrument_identity(
            " ".join(part for part in (title, target_hint) if part),
            explicit_instrument_type=task.get("instrument_type"),
            explicit_source="task.instrument_type",
            inferred_source="task.title_description_or_targets",
        )
    return resolution


def _task_instrument_identity_target_hint(task: Mapping[str, Any]) -> str:
    """Return comparison-target text useful for sparse task identity inference."""
    cross_validate = task.get("cross_validate")
    if not isinstance(cross_validate, Mapping):
        return ""

    hints: list[str] = []

    def add(value: Any) -> None:
        if value is None:
            return
        if isinstance(value, str):
            text = value.strip()
            if text:
                hints.append(text)
            return
        if isinstance(value, Mapping):
            for nested in value.values():
                add(nested)
            return
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            for nested in value:
                add(nested)

    add(cross_validate)
    return " ".join(hints)


_PROOF_LEGACY_DEFAULT_UNDERLIER = "SPX"
_PROOF_LEGACY_DEFAULT_EXPIRY = "2025-11-15"
_PROOF_LEGACY_VANILLA_MC_CONTRACT_IDS = frozenset({"T25", "T26", "T31", "T32"})


def _is_proof_legacy_task(task: Mapping[str, Any]) -> bool:
    corpus = str(task.get("task_corpus") or "").strip().lower()
    manifest = str(task.get("task_definition_manifest") or "").strip()
    return corpus == "proof_legacy" or manifest == "TASKS_PROOF_LEGACY.yaml"


def _proof_legacy_semantic_contract(task: dict, description: str):
    """Return an explicit semantic contract for sparse legacy proof rows."""
    if not _is_proof_legacy_task(task):
        return None

    task_id = str(task.get("id") or "").strip()
    if task_id in _PROOF_LEGACY_VANILLA_MC_CONTRACT_IDS:
        from trellis.agent.semantic_contracts import make_vanilla_option_contract

        return make_vanilla_option_contract(
            description=description,
            underliers=(_PROOF_LEGACY_DEFAULT_UNDERLIER,),
            observation_schedule=(_PROOF_LEGACY_DEFAULT_EXPIRY,),
            preferred_method="monte_carlo",
            underlying_asset_class="equity",
            option_type="call",
        )

    if task_id == "T15":
        from trellis.agent.semantic_contracts import make_vanilla_option_contract

        contract = make_vanilla_option_contract(
            description=description,
            underliers=(_PROOF_LEGACY_DEFAULT_UNDERLIER,),
            observation_schedule=(_PROOF_LEGACY_DEFAULT_EXPIRY,),
            preferred_method="pde_solver",
            underlying_asset_class="equity",
            option_type="call",
        )
        product = replace(
            contract.product,
            model_family="cev_diffusion",
            payoff_traits=tuple(
                dict.fromkeys(
                    (
                        *tuple(contract.product.payoff_traits),
                        "cev_process",
                        "model_parameter_dependence",
                    )
                )
            ),
        )
        blueprint = replace(
            contract.blueprint,
            primitive_families=("cev_theta_pde", "cev_spot_lattice"),
        )
        return replace(contract, product=product, blueprint=blueprint)

    if task_id == "T27":
        from trellis.agent.semantic_contracts import make_american_option_contract

        return make_american_option_contract(
            description=description,
            underliers=(_PROOF_LEGACY_DEFAULT_UNDERLIER,),
            observation_schedule=(_PROOF_LEGACY_DEFAULT_EXPIRY,),
            preferred_method="monte_carlo",
            exercise_style="american",
            underlying_asset_class="equity",
            option_type="put",
        )

    if task_id in {"T02", "T17", "T89"}:
        from trellis.agent.semantic_contracts import make_callable_bond_contract

        contract = task.get("benchmark_contract")
        if not isinstance(contract, Mapping):
            raise ValueError(
                f"{task_id} requires its named callable-bond proof fixture"
            )
        call_dates = contract.get("call_dates")
        if not isinstance(call_dates, (list, tuple)) or not call_dates:
            raise ValueError(f"{task_id} callable-bond fixture requires call_dates")
        return make_callable_bond_contract(
            description=description,
            observation_schedule=tuple(str(value) for value in call_dates),
            preferred_method="rate_tree",
            term_fields={
                key: (
                    tuple(str(value) for value in contract[key])
                    if key == "call_dates"
                    else contract[key]
                )
                for key in (
                    "currency",
                    "notional",
                    "coupon",
                    "start_date",
                    "end_date",
                    "call_dates",
                    "call_price",
                    "frequency",
                    "day_count",
                    "valuation_measure",
                    "output_unit",
                    "output_currency",
                    "coupon_rate_unit",
                    "call_price_quote_unit",
                    "tolerance_unit",
                )
                if key in contract
            },
        )

    if task_id == "T73":
        from trellis.agent.semantic_contracts import make_rate_style_swaption_contract

        contract = task.get("benchmark_contract")
        if not isinstance(contract, Mapping):
            raise ValueError("T73 requires a structured benchmark_contract")
        exercise_date = str(contract.get("exercise_date") or "").strip()
        if not exercise_date:
            raise ValueError("T73 swaption contract requires exercise_date")
        term_fields = {
            "currency": contract.get("currency"),
            "notional": contract.get("notional"),
            "fixed_coupon": contract.get("fixed_coupon"),
            "fixed_coupon_unit": contract.get("fixed_coupon_unit"),
            "settle_date": contract.get("settle_date"),
            "swap_start": contract.get("swap_start_date"),
            "swap_end": contract.get("maturity_date"),
            "swap_frequency": contract.get("fixed_frequency"),
            "fixed_leg_day_count": contract.get("fixed_day_count"),
            "floating_frequency": contract.get("float_frequency"),
            "float_leg_day_count": contract.get("float_day_count"),
            "model_time_day_count": contract.get("model_time_day_count"),
            "rate_index": contract.get("rate_index"),
            "discount_curve_name": contract.get("discount_curve_id"),
            "forecast_curve_name": contract.get("forecast_curve_id"),
            "black_vol_surface_id": contract.get("black_vol_surface_id"),
            "comparison_model_name": contract.get("comparison_model_name"),
            "comparison_model_parameter_set": contract.get(
                "comparison_model_parameter_set"
            ),
            "comparison_mean_reversion": contract.get(
                "comparison_mean_reversion"
            ),
            "comparison_sigma": contract.get("comparison_sigma"),
            "comparison_sigma_unit": contract.get("comparison_sigma_unit"),
            "comparison_quote_family": contract.get("comparison_quote_family"),
            "comparison_quote_convention": contract.get(
                "comparison_quote_convention"
            ),
            "comparison_quote_subject": contract.get("comparison_quote_subject"),
            "payer_receiver": contract.get("payer_receiver"),
            "exercise_value_convention": contract.get("exercise_value_convention"),
            "valuation_measure": contract.get("valuation_measure"),
            "output_unit": contract.get("output_unit"),
            "output_currency": contract.get("output_currency"),
            "tolerance_unit": contract.get("tolerance_unit"),
        }
        return make_rate_style_swaption_contract(
            description=description,
            observation_schedule=(exercise_date,),
            preferred_method="analytical",
            exercise_style="european",
            term_fields={
                key: value for key, value in term_fields.items() if value is not None
            },
        )

    if task_id == "E22":
        from trellis.agent.semantic_contracts import make_period_rate_option_strip_contract

        contract = task.get("benchmark_contract")
        if not isinstance(contract, Mapping):
            raise ValueError("E22 requires a structured benchmark_contract")
        return make_period_rate_option_strip_contract(
            description=description,
            instrument_class=str(contract["cap_floor"]),
            observation_schedule=tuple(str(value) for value in contract["fixing_dates"]),
            preferred_method="analytical",
            term_fields=dict(contract),
        )

    if task_id == "T102":
        from trellis.agent.semantic_contracts import make_terminal_basket_option_contract

        contract = task.get("benchmark_contract")
        if not isinstance(contract, Mapping):
            raise ValueError("T102 requires a structured benchmark_contract")
        return make_terminal_basket_option_contract(
            description=description,
            constituents=tuple(contract["underliers"]),
            expiry_date=benchmark_contract_spec_overrides(task, root=ROOT)[
                "expiry_date"
            ].isoformat(),
            notional=float(contract["notional"]),
            spots=tuple(float(value) for value in contract["spots"]),
            volatilities=tuple(
                float(value) for value in contract["volatilities"]
            ),
            dividend_yields=tuple(
                float(value) for value in contract["dividend_rates"]
            ),
            strike=float(contract["strike"]),
            correlation=tuple(
                tuple(float(value) for value in row)
                for row in contract["correlation"]
            ),
            day_count=str(contract["day_count"]),
            n_paths=int(contract["n_paths"]),
            n_steps=int(contract["n_steps"]),
            seed=int(contract["seed"]),
            mc_method=str(contract["mc_method"]),
            contract_profile="t102_two_asset_terminal_best_of_v1",
            preferred_method="analytical",
        )

    return None


def _proof_legacy_expected_honest_block(task: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return a deterministic honest-block packet for under-specified proof rows."""
    if not _is_proof_legacy_task(task):
        return None
    task_id = str(task.get("id") or "").strip()
    if task_id != "T18":
        return None

    summary = (
        "T18 names a log-space PDE transform for rate instruments, but the legacy "
        "proof row does not specify a concrete rate payoff, schedule, strike, or "
        "settlement rule. Pricing must fail closed until the product contract is explicit."
    )
    return {
        "reason": "proof_legacy_under_specified_rate_pde",
        "summary": summary,
        "blocker_report": {
            "summary": summary,
            "blockers": [
                {
                    "id": "missing_rate_product_payoff",
                    "category": "manifest_contract_gap",
                },
                {
                    "id": "missing_rate_product_schedule",
                    "category": "manifest_contract_gap",
                },
            ],
        },
        "repair_packet": {
            "packet_type": "manifest_contract_gap",
            "task_id": task_id,
            "missing_contract_fields": [
                "rate_product_payoff",
                "observation_or_exercise_schedule",
                "strike_or_coupon_terms",
                "settlement_rule",
            ],
            "suggested_action": (
                "Rewrite T18 as a concrete cap/floor, swaption, callable bond, "
                "or other named rate instrument before selecting a PDE transform."
            ),
        },
    }


def _declared_string_values(value: Any) -> tuple[str, ...]:
    """Normalize one manifest string or a YAML string sequence."""
    if isinstance(value, str):
        candidates = (value,)
    elif isinstance(value, (list, tuple)):
        candidates = value
    else:
        return ()
    return tuple(
        text
        for item in candidates
        if isinstance(item, str) and (text := item.strip())
    )


def _declared_expected_honest_block(task: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return a manifest-declared pricing block without product-specific dispatch."""
    if str(task.get("expected_outcome") or "").strip() != "honest_block":
        return None
    contract = task.get("honest_block_contract")
    blocker_ids = _declared_string_values(task.get("expected_blocker_ids"))
    if not isinstance(contract, Mapping) or not blocker_ids:
        return None

    reason = str(contract.get("reason") or "declared_expected_honest_block").strip()
    summary = str(contract.get("summary") or reason).strip()
    packet_type = str(contract.get("packet_type") or "semantic_contract_gap").strip()
    repair_packet = {
        "packet_type": packet_type,
        "task_id": str(task.get("id") or "").strip(),
        "missing_capabilities": list(
            _declared_string_values(contract.get("missing_capabilities"))
        ),
        "suggested_action": str(contract.get("suggested_action") or "").strip(),
    }
    follow_on_issue = str(contract.get("follow_on_issue") or "").strip()
    if follow_on_issue:
        repair_packet["follow_on_issue"] = follow_on_issue

    return {
        "reason": reason,
        "summary": summary,
        "blocker_report": {
            "summary": summary,
            "blockers": [
                {
                    "id": blocker_id,
                    "category": blocker_id.partition(":")[0],
                }
                for blocker_id in blocker_ids
            ],
        },
        "repair_packet": repair_packet,
    }


def _expected_honest_block_for_task(task: Mapping[str, Any]) -> dict[str, Any] | None:
    """Resolve explicit manifest blocks before legacy sparse-row compatibility."""
    return _declared_expected_honest_block(task) or _proof_legacy_expected_honest_block(task)


def _proof_legacy_comparison_build_result(
    task: Mapping[str, Any],
    target: ComparisonBuildTarget,
):
    """Return deterministic local build results for sparse proof-only targets."""
    if not _is_proof_legacy_task(task):
        return None
    task_id = str(task.get("id") or "").strip()
    if task_id == "T27":
        payoff_cls = _PROOF_AMERICAN_LSM_TARGETS.get(target.target_id)
    else:
        payoff_cls = _PROOF_DETERMINISTIC_TARGETS.get(task_id, {}).get(target.target_id)
    if payoff_cls is None:
        return None

    artifact_contract = declared_comparison_target_contract(
        getattr(payoff_cls, "__trellis_comparison_bindings__", None),
        target.target_id,
    )
    if artifact_contract is None:
        return None

    target_contract_payload = artifact_contract.to_payload()
    selected_semantic_axes = {
        key: value
        for key, value in {
            "payoff_family": artifact_contract.payoff_family,
            "exercise_style": artifact_contract.exercise_style,
            "model_family": artifact_contract.model_family,
            "observation_style": artifact_contract.observation_style,
            **dict(artifact_contract.semantic_axes),
        }.items()
        if value not in {None, ""}
    }
    execution_binding = {
        "comparison_target_contract": target_contract_payload,
        "comparison_binding_evidence_source": (
            "deterministic_proof_artifact_declaration"
        ),
        "validation_binding_evidence_source": "declared_proof_bundle_not_executed",
        "selected_method": artifact_contract.method,
        "selected_route_id": artifact_contract.route_id,
        "selected_route_family": artifact_contract.route_family,
        "selected_backend_binding_id": artifact_contract.backend_binding_id,
        "selected_validation_bundle_id": artifact_contract.validation_bundle_id,
        "selected_semantic_axes": selected_semantic_axes,
    }

    return SimpleNamespace(
        success=True,
        attempts=0,
        gap_confidence=1.0,
        knowledge_gaps=[],
        payoff_cls=payoff_cls,
        failures=[],
        reflection={},
        agent_observations=[
            {
                "agent": "task_runtime",
                "kind": "deterministic_proof_target",
                "summary": (
                    f"Resolved proof legacy {task_id} target `{target.target_id}` "
                    f"to `{payoff_cls.__name__}` without generation."
                ),
            }
        ],
        knowledge_summary={
            "deterministic_proof_target": target.target_id,
            "deterministic_proof_payoff_class": payoff_cls.__name__,
        },
        token_usage_summary={},
        intra_run_learning={},
        platform_trace_path=None,
        platform_request_id=None,
        analytical_trace_path=None,
        analytical_trace_text_path=None,
        audit_record_path=None,
        execution_module_name=payoff_cls.__module__,
        execution_module_path=None,
        execution_file_path=None,
        admission_target_module_name=None,
        admission_target_module_path=None,
        admission_target_file_path=None,
        comparison_target_contract=target_contract_payload,
        execution_binding=execution_binding,
        comparison_binding_evidence_source=(
            "deterministic_proof_artifact_declaration"
        ),
        validation_binding_evidence_source="declared_proof_bundle_not_executed",
        selected_method=artifact_contract.method,
        selected_route_id=artifact_contract.route_id,
        selected_route_family=artifact_contract.route_family,
        selected_backend_binding_id=artifact_contract.backend_binding_id,
        selected_validation_bundle_id=artifact_contract.validation_bundle_id,
        selected_semantic_axes=selected_semantic_axes,
        blocker_details=None,
        generation_evidence={
            "policy": GenerationPolicy.DETERMINISTIC_ALLOWED.value,
            "artifact_origin": ArtifactOrigin.DETERMINISTIC_PROOF_ARTIFACT.value,
            "agent_synthesis_attempted": False,
            "agent_synthesis_observed": False,
        },
        post_build_tracking={
            "active_flags": [],
            "events": [],
            "latest_phase": "deterministic_proof_target",
            "latest_status": "ok",
        },
    )


def task_to_semantic_contract(task: dict):
    """Draft the canonical semantic contract for a semantic basket request, if any."""
    from trellis.agent.semantic_contracts import draft_semantic_contract

    description = _effective_task_description(task)
    bridged = _physical_bermudan_extension_semantic_contract(task, description)
    if bridged is not None:
        return bridged
    bridged = _p006_extension_semantic_contract(task, description)
    if bridged is not None:
        return bridged
    bridged = _proof_legacy_semantic_contract(task, description)
    if bridged is not None:
        return bridged

    try:
        return draft_semantic_contract(
            description,
            instrument_type=task_to_instrument_type(task),
        )
    except ValueError:
        return None


def _physical_bermudan_extension_semantic_contract(
    task: Mapping[str, Any],
    description: str,
):
    """Build the strict P005 semantic contract directly from authored fields."""
    extension_contract = task.get("extension_contract")
    if not isinstance(extension_contract, Mapping):
        return None
    product = str(extension_contract.get("product") or "").strip().lower()
    if product != "physical_bermudan_swaption":
        return None

    from trellis.agent.semantic_contracts import (
        make_physical_bermudan_swaption_contract,
    )

    authored_terms = benchmark_contract_spec_overrides(task, root=ROOT)
    strict_term_names = (
        "notional",
        "fixed_rate",
        "exercise_dates",
        "exercise_to_swap_start",
        "swap_maturity",
        "payer_receiver",
        "settlement_type",
        "currency",
        "discount_curve_id",
        "forecast_curve_id",
        "hull_white_parameter_source",
        "fixed_frequency",
        "fixed_day_count",
        "fixed_calendar_name",
        "fixed_business_day_adjustment",
        "fixed_stub_rule",
        "fixed_roll_convention",
        "fixed_payment_lag_business_days",
        "floating_frequency",
        "floating_day_count",
        "floating_calendar_name",
        "floating_business_day_adjustment",
        "floating_stub_rule",
        "floating_roll_convention",
        "floating_fixing_lag_business_days",
        "floating_reset_lag_business_days",
        "floating_payment_lag_business_days",
        "floating_rate_index",
        "floating_compounding",
        "floating_gearing",
        "floating_spread",
        "model_time_day_count",
        "model_time_calendar_name",
        "projection_policy",
        "lattice_steps",
        "lattice_date_tolerance_days",
    )
    missing = tuple(name for name in strict_term_names if name not in authored_terms)
    if missing:
        raise ValueError(
            "physical_bermudan_swaption extension contract is missing authored "
            f"fields: {', '.join(missing)}"
        )
    return make_physical_bermudan_swaption_contract(
        description=description,
        preferred_method="rate_tree",
        **{name: authored_terms[name] for name in strict_term_names},
    )


_P006_EXTENSION_CONTRACT_FIELDS = frozenset(
    {
        "product",
        "currency",
        "notional",
        "maturity_tenor",
        "nth",
        "basket_names",
        "basket_weights",
        "spread",
        "recovery_rate",
        "copula_family",
        "correlation",
        "day_count",
        "settlement_rule",
        "valuation_measure",
        "marginal_credit_policy",
        "recovery_policy",
        "correlation_policy",
        "discounting_policy",
        "spread_quote_convention",
        "spread_to_hazard_mapping",
        "premium_leg",
        "spread_risk_bump",
    }
)


def _p006_extension_semantic_contract(
    task: Mapping[str, Any],
    description: str,
):
    """Build P006 directly from its authored bounded terminal-protection terms."""
    if str(task.get("id") or "").strip() != "P006":
        return None
    extension_contract = task.get("extension_contract")
    if not isinstance(extension_contract, Mapping):
        raise ValueError("P006 requires a structured extension_contract")

    unexpected = tuple(
        sorted(set(extension_contract).difference(_P006_EXTENSION_CONTRACT_FIELDS))
    )
    if unexpected:
        raise ValueError(
            "P006 extension_contract contains unsupported authored fields: "
            + ", ".join(unexpected)
        )

    authored_terms = benchmark_contract_spec_overrides(task, root=ROOT)
    from trellis.agent.semantic_contracts import make_nth_to_default_contract

    return make_nth_to_default_contract(
        description=description,
        observation_schedule=(authored_terms["end_date"].isoformat(),),
        reference_entities=tuple(authored_terms["basket_names"]),
        reference_weights=tuple(authored_terms["basket_weights"]),
        trigger_rank=int(authored_terms["n_th"]),
        credit_spread=float(authored_terms["spread"]),
        notional=float(authored_terms["notional"]),
        recovery=float(authored_terms["recovery"]),
        correlation=float(authored_terms["correlation"]),
        day_count=extension_contract["day_count"],
        currency=str(extension_contract["currency"]),
        copula_family=str(extension_contract["copula_family"]),
        settlement_rule=str(extension_contract["settlement_rule"]),
        valuation_measure=str(extension_contract["valuation_measure"]),
        marginal_credit_policy=str(extension_contract["marginal_credit_policy"]),
        recovery_policy=str(extension_contract["recovery_policy"]),
        correlation_policy=str(extension_contract["correlation_policy"]),
        discounting_policy=str(extension_contract["discounting_policy"]),
        spread_quote_convention=str(extension_contract["spread_quote_convention"]),
        spread_to_hazard_mapping=str(extension_contract["spread_to_hazard_mapping"]),
        premium_leg=str(extension_contract["premium_leg"]),
        spread_risk_bump=float(extension_contract["spread_risk_bump"]),
        contract_profile="p006_bounded_terminal_protection_v1",
        preferred_method="copula",
    )


def _semantic_contract_instrument_type(semantic_contract) -> str | None:
    """Return the contract's instrument class when text identity is absent."""
    product = getattr(semantic_contract, "product", None)
    instrument_class = getattr(product, "instrument_class", None)
    normalized = normalize_instrument_type(instrument_class)
    return normalized or None


def _runtime_snapshot_reference(market_context: dict[str, Any]) -> dict[str, Any]:
    """Return a stable snapshot reference for runtime replay metadata."""
    payload = {
        "source": market_context.get("source"),
        "as_of": market_context.get("as_of"),
        "selected_components": dict(market_context.get("selected_components") or {}),
        "selected_curve_names": dict(market_context.get("selected_curve_names") or {}),
        "available_capabilities": list(market_context.get("available_capabilities") or ()),
        "metadata": dict(market_context.get("metadata") or {}),
    }
    if market_context.get("market_parameter_trace"):
        payload["market_parameter_trace"] = dict(market_context.get("market_parameter_trace") or {})
    return payload


def _explicit_simulation_seed(task: dict, market_context: dict[str, Any]) -> tuple[int | None, str]:
    """Return an explicit simulation seed if the task or market metadata provided one."""
    metadata = dict(market_context.get("metadata") or {})
    benchmark_contract = task.get("benchmark_contract")
    benchmark_contract = (
        benchmark_contract if isinstance(benchmark_contract, Mapping) else {}
    )
    extension_contract = task.get("extension_contract")
    extension_contract = (
        extension_contract if isinstance(extension_contract, Mapping) else {}
    )
    target_seed_candidates = ()
    if str(task.get("id") or "").strip() == "T73":
        # The exact T73 proof has one stochastic target. Its spec override is
        # what the generated estimator executes, not a generic replay default.
        # Do not extend this to arbitrary multi-target tasks by picking one seed.
        cross_validate = task.get("cross_validate")
        targets = (
            cross_validate.get("target_contracts")
            if isinstance(cross_validate, Mapping)
            else None
        )
        target = targets.get("hw_mc") if isinstance(targets, Mapping) else None
        overrides = target.get("spec_overrides") if isinstance(target, Mapping) else None
        if isinstance(overrides, Mapping):
            target_seed_candidates = (
                (
                    "task.cross_validate.target_contracts.hw_mc.spec_overrides.seed",
                    overrides.get("seed"),
                ),
            )
    seed_candidates = (
        *target_seed_candidates,
        ("task.simulation_seed", task.get("simulation_seed")),
        ("task.seed", task.get("seed")),
        ("task.benchmark_contract.seed", benchmark_contract.get("seed")),
        ("task.extension_contract.seed", extension_contract.get("seed")),
        ("market.metadata.simulation_seed", metadata.get("simulation_seed")),
        ("market.metadata.seed", metadata.get("seed")),
    )
    for source, value in seed_candidates:
        if value is None or value == "":
            continue
        try:
            return int(value), source
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid simulation seed from {source}: {value!r}") from exc
    return None, ""


def _stable_seed(payload: dict[str, Any]) -> int:
    """Derive a deterministic non-negative simulation seed from stable metadata."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return int.from_bytes(hashlib.blake2s(encoded, digest_size=8).digest(), "big")


def _runtime_simulation_identity(
    task: dict,
    *,
    instrument_identity: InstrumentIdentityResolution,
    semantic_contract,
    market_context: dict[str, Any],
) -> dict[str, Any]:
    """Return deterministic Monte Carlo replay metadata for the current task slice."""
    snapshot_reference = _runtime_snapshot_reference(market_context)
    evaluation_tags = _runtime_evaluation_tags(
        task,
        semantic_contract=semantic_contract,
        market_context=market_context,
    )
    semantic_id = getattr(getattr(semantic_contract, "product", None), "semantic_id", None)
    base_payload = {
        "task_id": task["id"],
        "task_title": task["title"],
        "description": task_to_description(task),
        "instrument_type": instrument_identity.instrument_type,
        "instrument_identity_source": instrument_identity.source,
        "semantic_contract_id": semantic_id,
        "snapshot_reference": snapshot_reference,
        "evaluation_tags": evaluation_tags,
    }
    explicit_seed, seed_source = _explicit_simulation_seed(task, market_context)
    if explicit_seed is None:
        explicit_seed = _stable_seed(base_payload)
        seed_source = "derived_from_request_and_snapshot"
    stream_digest = hashlib.blake2s(
        json.dumps(
            {**base_payload, "seed": explicit_seed},
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8"),
        digest_size=8,
    ).hexdigest()
    sample_source = {
        "kind": "market_snapshot",
        "source": snapshot_reference.get("source"),
        "as_of": snapshot_reference.get("as_of"),
        "snapshot_reference": snapshot_reference,
    }
    sample_indexing = {
        "kind": "path_index",
        "ordering": "simulation_generation_order",
        "start": 0,
    }
    return {
        "seed": explicit_seed,
        "seed_source": seed_source,
        "sample_source": sample_source,
        "sample_indexing": sample_indexing,
        "simulation_stream_id": f"{task['id']}:{stream_digest}",
        "replay_key": f"{task['id']}:{stream_digest}",
    }


def _runtime_evaluation_tags(
    task: dict,
    *,
    semantic_contract,
    market_context: dict[str, Any],
) -> tuple[str, ...]:
    """Return deterministic tags that identify one runtime/eval slice."""
    tags: list[str] = ["task_runtime"]
    construct = task.get("construct")
    if isinstance(construct, (list, tuple)):
        construct_text = ",".join(
            str(item).strip().lower()
            for item in construct
            if str(item).strip()
        )
    else:
        construct_text = str(construct or "").strip().lower()
    if construct_text:
        tags.append(f"construct:{construct_text}")
    source = str(market_context.get("source") or "").strip().lower()
    if source:
        tags.append(f"market:{source}")
    if task.get("cross_validate"):
        tags.append("comparison")
    if semantic_contract is not None:
        tags.append("semantic_contract")
        semantic_id = getattr(getattr(semantic_contract, "product", None), "semantic_id", None)
        if semantic_id:
            tags.append(f"semantic:{semantic_id}")
    return tuple(dict.fromkeys(tags))


def _runtime_contract_metadata(
    task: dict,
    *,
    description: str,
    instrument_type: str | None,
    instrument_identity_source: str,
    semantic_contract,
    market_context: dict[str, Any],
    trace_identifier: str | None = None,
    trace_path: str | None = None,
) -> dict[str, Any]:
    """Build the runtime contract payload carried through request and result metadata."""
    from trellis.agent.semantic_contracts import semantic_contract_summary

    summary = semantic_contract_summary(semantic_contract) if semantic_contract is not None else None
    simulation_identity = _runtime_simulation_identity(
        task,
        instrument_identity=InstrumentIdentityResolution(
            instrument_type=instrument_type,
            source=instrument_identity_source,
        ),
        semantic_contract=semantic_contract,
        market_context=market_context,
    )
    runtime_contract: dict[str, Any] = {
        "task_id": task["id"],
        "task_title": task["title"],
        "description": description,
        "instrument_type": instrument_type,
        "instrument_identity_source": instrument_identity_source,
        "semantic_contract": summary,
        "semantic_contract_id": getattr(getattr(semantic_contract, "product", None), "semantic_id", None),
        "snapshot_reference": _runtime_snapshot_reference(market_context),
        "selected_curve_names": dict(market_context.get("selected_curve_names") or {}),
        "market_provenance": dict(market_context.get("provenance") or {}),
        "evaluation_tags": _runtime_evaluation_tags(
            task,
            semantic_contract=semantic_contract,
            market_context=market_context,
        ),
        "simulation_identity": simulation_identity,
        "simulation_seed": simulation_identity["seed"],
        "sample_source": simulation_identity["sample_source"],
        "sample_indexing": simulation_identity["sample_indexing"],
        "simulation_stream_id": simulation_identity["simulation_stream_id"],
        "replay_key": simulation_identity["replay_key"],
    }
    if market_context.get("market_parameter_trace"):
        runtime_contract["market_parameter_trace"] = dict(
            market_context.get("market_parameter_trace") or {}
        )
    if trace_identifier is not None:
        runtime_contract["trace_identifier"] = trace_identifier
    if trace_path is not None:
        runtime_contract["trace_path"] = trace_path
    return runtime_contract


def _trace_observability(trace_path: str | None) -> dict[str, Any]:
    """Extract replay-relevant guardrail status from a persisted platform trace."""
    from trellis.agent.cycle_surface import build_cycle_result_surface

    if not trace_path:
        return {"agent_cycle": build_cycle_result_surface(None)}

    path = Path(trace_path)
    if not path.exists():
        return {
            "trace_path": str(path),
            "agent_cycle": build_cycle_result_surface(None),
        }

    try:
        import yaml

        trace = yaml.safe_load(path.read_text()) or {}
    except Exception:
        return {
            "trace_path": str(path),
            "agent_cycle": build_cycle_result_surface(None),
        }

    observability: dict[str, Any] = {
        "trace_path": str(path),
        "trace_status": trace.get("status"),
        "trace_outcome": trace.get("outcome"),
    }
    cycle_report = trace.get("cycle_report")
    if isinstance(cycle_report, dict):
        observability["cycle_report"] = cycle_report
        observability["agent_cycle"] = build_cycle_result_surface(cycle_report)
    else:
        observability["agent_cycle"] = build_cycle_result_surface(None)
    details = dict(trace.get("details") or {})
    candidates: list[dict[str, Any]] = [details]
    for item in trace.get("events", []):
        if not isinstance(item, dict):
            continue
        candidates.append(item)
        nested_details = item.get("details")
        if isinstance(nested_details, dict):
            candidates.append(nested_details)
    for candidate in candidates:
        source_sanitization = candidate.get("source_sanitization")
        if isinstance(source_sanitization, dict):
            observability["source_sanitization"] = source_sanitization
            observability["source_status"] = source_sanitization.get("source_status")
        parse_status = candidate.get("parse_status")
        if parse_status:
            observability["parse_status"] = parse_status
        correlation_preflight = candidate.get("correlation_preflight")
        if isinstance(correlation_preflight, dict):
            observability["correlation_preflight"] = correlation_preflight
            observability["correlation_status"] = correlation_preflight.get(
                "correlation_status"
            )
    return observability


def run_task(
    task: dict,
    market_state,
    *,
    model: str = "gpt-5.4-mini",
    force_rebuild: bool = True,
    fresh_build: bool = False,
    generation_policy: str | GenerationPolicy = GenerationPolicy.DETERMINISTIC_ALLOWED,
    validation: str = "standard",
    max_retries: int = 3,
    knowledge_profile: str | None = None,
    build_fn: Callable[..., Any] | None = None,
    timer: Callable[[], float] = time,
    now_fn: Callable[[], datetime] = datetime.now,
    payoff_factory: Callable[[type, object, date], Any] | None = None,
    price_fn: Callable[[Any, Any], float] | None = None,
    task_run_storage_root: Path | None = None,
    task_run_storage_layout: str = "repo",
    recovery_mode: str | RecoveryMode = RecoveryMode.STRICT,
    execution_mode_override: str | None = None,
    llm_cassette_metadata: Mapping[str, Any] | None = None,
) -> dict:
    """Execute one task with separate artifact-freshness and source-origin policy."""
    is_t89_duration_proof = str(task.get("id") or "").strip() == "T89"
    task_admission_error = None
    supplied_provenance = None
    if is_t89_duration_proof:
        from trellis.agent.task_manifest_validation import (
            TaskManifestValidationError,
            assert_executable_task_selection,
        )

        # Use the same reserved identity for admission and semantic routing.
        # Keep the caller's labels available for audit without mutating its task.
        identity = {
            "id": "T89", "task_corpus": "proof_legacy",
            "task_definition_manifest": "TASKS_PROOF_LEGACY.yaml",
        }
        if any(task.get(key) != value for key, value in identity.items()):
            supplied_provenance = {key: task.get(key) for key in identity}
        task = {**task, **identity}
        try:
            assert_executable_task_selection([task])
        except TaskManifestValidationError as exc:
            # Preserve the normal result/persistence path without attempting
            # semantic setup on the rejected contract.
            task_admission_error = exc
    else:
        assert_executable_task_disposition([task])
    if (
        str(task.get("task_kind") or "").strip() == "fpml_conformance"
        and not is_t89_duration_proof
    ):
        from trellis.agent.fpml_conformance import run_fpml_conformance_task

        market_state, _market_context = build_market_state_for_task(task, market_state)
        return run_fpml_conformance_task(
            task,
            market_state,
            timer=timer,
            now_fn=now_fn,
            task_run_storage_root=task_run_storage_root,
            task_run_storage_layout=task_run_storage_layout,
        )

    from trellis.agent.cassette import current_llm_cassette_context
    from trellis.agent.evals import (
        task_result_outcome_class,
        task_result_passed_expectation,
    )
    from trellis.agent.task_run_store import persist_task_run_record, summarize_task_learning

    if build_fn is None:
        from trellis.agent.knowledge.autonomous import build_with_knowledge

        build_fn = build_with_knowledge

    recovery_mode_value = normalize_recovery_mode(recovery_mode)
    generation_policy_value = normalize_generation_policy(generation_policy)
    task_id = task["id"]
    if task_admission_error is not None:
        task_title = task.get("title", "")
        description = ""
        instrument_identity = InstrumentIdentityResolution(
            instrument_type=None, source="task_contract_rejected",
        )
        instrument_type = None
        semantic_contract = None
        construct_methods = []
        comparison_targets = []
        computational_problem_report = None
    else:
        task_title = task["title"]
        description = _effective_task_description(task)
        instrument_identity = task_to_instrument_identity(task)
        instrument_type = instrument_identity.instrument_type
        semantic_contract = task_to_semantic_contract(task)
        semantic_instrument_type = _semantic_contract_instrument_type(semantic_contract)
        if semantic_instrument_type is not None and (
            instrument_type is None
            or instrument_identity.source
            in {"task.title_or_description", "task.title_description_or_targets"}
        ):
            instrument_type = semantic_instrument_type
            instrument_identity = InstrumentIdentityResolution(
                instrument_type=instrument_type,
                source="semantic_contract.product.instrument_class",
            )
        construct_methods = _task_construct_methods(task)
        comparison_targets = _task_comparison_targets(task, construct_methods)
        computational_problem_report = classify_stochastic_vol_task(task)
    comparison_task = len(comparison_targets) > 1
    computational_problem_payload = (
        computational_problem_report.to_payload()
        if computational_problem_report is not None
        else None
    )
    cassette_context = current_llm_cassette_context()
    offline_local_agents = _env_flag("TRELLIS_OFFLINE_LOCAL_AGENTS")
    default_execution_mode = "offline_local_agents" if offline_local_agents else "live"
    execution_mode = str(
        execution_mode_override
        or (
            f"cassette_{cassette_context['mode']}"
            if cassette_context is not None
            else default_execution_mode
        )
    ).strip() or default_execution_mode
    llm_cassette_payload = (
        dict(llm_cassette_metadata)
        if llm_cassette_metadata is not None
        else (dict(cassette_context) if cassette_context is not None else None)
    )
    post_build_learning_policy = determine_post_build_learning_policy(
        execution_mode=execution_mode,
        artifact_policy=artifact_policy_for_build(
            force_rebuild=force_rebuild,
            fresh_build=fresh_build,
        ),
        recovery_mode=recovery_mode_value.value,
    ).to_payload()

    print(f"\n{'=' * 60}")
    print(f"  {task_id}: {task_title}")
    print(f"  instrument_type={instrument_type}")
    if construct_methods:
        print(f"  construct_methods={construct_methods}")
    if comparison_task:
        # Surface the multi-target harness shape so the per-task token cost
        # is interpretable in context: a 2-target harness builds twice (e.g.
        # one LLM-built construct-method target plus one named reference
        # target) and the costs aggregate.  See QUA-877 for the F001 case
        # study where this caused legitimate self-test work to look like a
        # short-circuit asymmetry.
        target_summary = ", ".join(
            f"{t.target_id}{'(ref)' if t.is_reference else ''}"
            for t in comparison_targets
        )
        print(f"  harness_targets={len(comparison_targets)} [{target_summary}]")
    print(f"{'=' * 60}")

    t0 = timer()
    result_data = {
        "task_id": task_id,
        "title": task_title,
        "instrument_type": instrument_type,
        "instrument_identity_source": instrument_identity.source,
        "start_time": now_fn().isoformat(),
        "run_started_at": now_fn().isoformat(),
        "comparison_task": comparison_task,
        "construct_methods": construct_methods,
        "comparison_targets": [target.target_id for target in comparison_targets],
        "comparison_target_contracts": [
            target.contract.to_payload() for target in comparison_targets
        ],
        "cross_validate": task.get("cross_validate"),
        "new_component": task.get("new_component"),
        "semantic_contract_id": getattr(getattr(semantic_contract, "product", None), "semantic_id", None),
        "runtime_controls": _runtime_bisection_controls(),
        "execution_mode": execution_mode,
        "task_corpus": str(task.get("task_corpus") or ""),
        "task_definition_version": task.get("task_definition_version"),
        "task_definition_manifest": str(task.get("task_definition_manifest") or ""),
        "market_scenario_id": str(task.get("market_scenario_id") or ""),
        "recovery_mode": recovery_mode_value.value,
        "generation_policy": generation_policy_value.value,
        "generation_evidence": {
            "policy": generation_policy_value.value,
            "artifact_origins": [],
            "agent_synthesis_attempted": False,
            "agent_synthesis_observed": False,
        },
        "post_build_learning_policy": post_build_learning_policy,
        "recovery_attempts": [],
    }
    if supplied_provenance is not None:
        result_data["supplied_task_provenance"] = supplied_provenance
    if computational_problem_payload is not None:
        result_data["computational_problem"] = computational_problem_payload
    if llm_cassette_payload is not None:
        result_data["llm_cassette"] = llm_cassette_payload
    if task_admission_error is not None:
        result_data["attempts"] = 0

    try:
        if task_admission_error is not None:
            raise task_admission_error
        expected_honest_block = _expected_honest_block_for_task(task)
        if expected_honest_block is not None:
            raise ExpectedTaskHonestBlock(expected_honest_block)
        _validate_task_contract(task, instrument_type, construct_methods)
        validate_generation_policy_request(
            policy=generation_policy_value,
            fresh_build=fresh_build,
            recovery_mode=recovery_mode_value.value,
            execution_mode=execution_mode,
        )
        market_state, market_context = build_market_state_for_task(task, market_state)
        runtime_contract = _runtime_contract_metadata(
            task,
            description=description,
            instrument_type=instrument_type,
            instrument_identity_source=instrument_identity.source,
            semantic_contract=semantic_contract,
            market_context=market_context,
        )
        if computational_problem_payload is not None:
            runtime_contract["computational_problem"] = computational_problem_payload
        task_benchmark_spec_overrides = benchmark_spec_overrides(task)
        base_request_metadata = {
            "task_id": task_id,
            "task_title": task["title"],
            "task_corpus": str(task.get("task_corpus") or ""),
            "instrument_type": instrument_type,
            "instrument_identity_source": instrument_identity.source,
            "runtime_contract": runtime_contract,
            "post_build_learning_policy": post_build_learning_policy,
            "generation_policy": generation_policy_value.value,
        }
        if task_benchmark_spec_overrides:
            base_request_metadata["benchmark_spec_overrides"] = dict(task_benchmark_spec_overrides)
        if knowledge_profile:
            base_request_metadata["knowledge_profile"] = knowledge_profile
        if semantic_contract is not None:
            from trellis.agent.semantic_contracts import semantic_contract_summary

            base_request_metadata["semantic_contract"] = semantic_contract_summary(semantic_contract)
        if computational_problem_payload is not None:
            base_request_metadata["computational_problem"] = computational_problem_payload
        result_data["market_context"] = market_context
        result_data["runtime_contract"] = runtime_contract
        if comparison_task:
            method_results = {}
            live_results = {}
            for target in comparison_targets:
                build_kwargs = {
                    "description": _description_for_comparison_target(description, target),
                    "instrument_type": instrument_type,
                    "preferred_method": target.preferred_method,
                    "comparison_target": target.target_id,
                    "request_metadata": {
                        **base_request_metadata,
                        "comparison_target": target.target_id,
                        "preferred_method": target.preferred_method,
                        "comparison_target_contract": target.contract.to_payload(),
                    },
                    "model": model,
                    "market_state": market_state,
                    "max_retries": max_retries,
                    "validation": validation,
                    "force_rebuild": force_rebuild,
                    "fresh_build": fresh_build,
                    "generation_policy": generation_policy_value.value,
                }
                if semantic_contract is not None:
                    build_kwargs["semantic_contract"] = semantic_contract
                if computational_problem_report is not None:
                    target_payload = computational_problem_report.target_payload(target.target_id)
                    if target_payload is not None:
                        build_kwargs["request_metadata"]["computational_problem_target"] = target_payload
                        repair_packet = target_payload.get("repair_packet")
                    else:
                        repair_packet = None
                else:
                    repair_packet = None
                deterministic_result = (
                    _proof_legacy_comparison_build_result(task, target)
                    if generation_policy_value is GenerationPolicy.DETERMINISTIC_ALLOWED
                    else None
                )
                semantic_composition_result = (
                    _physical_bermudan_method_composition_result(
                        semantic_contract,
                        target,
                        generation_policy=generation_policy_value,
                    )
                )
                if deterministic_result is not None:
                    result = deterministic_result
                elif semantic_composition_result is not None:
                    result = semantic_composition_result
                elif repair_packet:
                    result = _blocked_result_for_repair_packet(
                        target.target_id,
                        repair_packet,
                        preferred_method=target.preferred_method,
                        generation_policy=generation_policy_value,
                    )
                else:
                    result = build_fn(**build_kwargs)
                payload = _build_result_payload(
                    result,
                    preferred_method=target.preferred_method,
                    reference_target=target.is_reference,
                    task_kind="pricing",
                    comparison_target_contract=target.contract,
                    generation_policy=generation_policy_value,
                )
                if semantic_composition_result is not None:
                    recovery_record = None
                else:
                    result, payload, recovery_record = _maybe_retry_with_intra_run_learning(
                        build_fn=build_fn,
                        build_kwargs=build_kwargs,
                        initial_result=result,
                        initial_payload=payload,
                        target_id=target.target_id,
                        preferred_method=target.preferred_method,
                        reference_target=target.is_reference,
                        task_kind="pricing",
                        instrument_type=instrument_type,
                        recovery_mode=recovery_mode_value,
                        comparison_target_contract=target.contract,
                    )
                if recovery_record is not None:
                    result_data.setdefault("recovery_attempts", []).append(recovery_record)
                live_results[target.target_id] = result
                method_results[target.target_id] = payload

            elapsed = timer() - t0
            successful_methods = [
                method for method, payload in method_results.items()
                if payload["success"]
            ]
            lesson_ids = [
                payload["reflection"].get("lesson_captured")
                for payload in method_results.values()
                if payload["reflection"].get("lesson_captured")
            ]
            lesson_contracts = [
                payload["reflection"].get("lesson_contract")
                for payload in method_results.values()
                if payload["reflection"].get("lesson_contract") is not None
            ]
            lesson_promotion_outcomes = [
                payload["reflection"].get("lesson_promotion_outcome")
                for payload in method_results.values()
                if payload["reflection"].get("lesson_promotion_outcome") is not None
            ]
            all_gaps = sorted({
                gap
                for payload in method_results.values()
                for gap in payload["knowledge_gaps"]
            })
            if is_t89_duration_proof and price_fn is None:
                from functools import partial
                from trellis.agent.task_analytics import price_callable_duration_anchor

                price_fn = partial(price_callable_duration_anchor, fixture=task["benchmark_contract"])
            cross_validation = _cross_validate_comparison_task(
                comparison_targets,
                live_results,
                market_state,
                configured_targets=task.get("cross_validate") or {},
                payoff_factory=payoff_factory
                or (
                    lambda payoff_cls, spec_schema, settle, target_contract: _make_test_payoff(
                        payoff_cls,
                        (
                            spec_schema
                            or _infer_spec_schema_from_module(
                                import_module(payoff_cls.__module__),
                                payoff_cls,
                            )
                        ),
                        settle,
                        market_state=market_state,
                        spec_overrides={
                            **task_benchmark_spec_overrides,
                            **dict(target_contract.spec_overrides),
                        },
                    )
                ),
                price_fn=price_fn,
            )
            for target_id, artifact_binding in dict(
                cross_validation.get("artifact_coherence") or {}
            ).items():
                if target_id in method_results:
                    method_results[target_id]["artifact_binding"] = dict(
                        artifact_binding
                    )
            for target_id, acceptance in dict(
                cross_validation.get("target_acceptance") or {}
            ).items():
                if target_id in method_results:
                    method_results[target_id]["acceptance"] = dict(acceptance)
            comparison_outputs = {
                str(target_id): dict(target_outputs)
                for target_id, target_outputs in dict(
                    cross_validation.get("outputs") or {}
                ).items()
            }
            for target_id, target_outputs in comparison_outputs.items():
                if target_id not in method_results or "price" not in target_outputs:
                    continue
                method_results[target_id]["price"] = float(target_outputs["price"])
                if any(name != "price" for name in target_outputs):
                    method_results[target_id]["benchmark_outputs"] = dict(
                        target_outputs
                    )
            _write_benchmark_sidecars(method_results, cross_validation)
            promotion_candidates: dict[str, str] = {}
            if (
                fresh_build
                and all(payload["success"] for payload in method_results.values())
                and cross_validation["status"] == "passed"
                and any(
                    _payload_has_observed_model_synthesis(payload)
                    for payload in method_results.values()
                )
            ):
                promotion_candidates = _record_promotion_candidates(
                    task=task,
                    instrument_type=instrument_type,
                    market_context=market_context,
                    live_results=live_results,
                    method_results=method_results,
                    cross_validation=cross_validation,
                )
                for target_id, candidate_path in promotion_candidates.items():
                    payload = method_results.get(target_id)
                    if not payload or not candidate_path:
                        continue
                    payload.setdefault("reflection", {})["promotion_candidate_saved"] = candidate_path
                    payload["artifacts"] = _artifacts_from_payload(payload)

            reflection_payload = {
                "lesson_captured": lesson_ids,
                "lesson_contract": lesson_contracts,
                "lesson_promotion_outcome": lesson_promotion_outcomes,
                "cookbook_enriched": any(
                    payload["reflection"].get("cookbook_enriched")
                    for payload in method_results.values()
                ),
                "method_reflections": {
                    method: payload["reflection"]
                    for method, payload in method_results.items()
                },
            }
            if promotion_candidates:
                reflection_payload["promotion_candidate_saved"] = _unique_strings(
                    promotion_candidates.values()
                )
            result_data.update({
                "success": (
                    all(payload["success"] for payload in method_results.values())
                    and cross_validation["status"] == "passed"
                ),
                "attempts": sum(payload["attempts"] for payload in method_results.values()),
                "elapsed_seconds": round(elapsed, 1),
                "gap_confidence": round(mean(
                    payload["gap_confidence"] for payload in method_results.values()
                ), 2) if method_results else 0.0,
                "knowledge_gaps": all_gaps,
                "method_results": method_results,
                "artifacts": _aggregate_artifacts(method_results),
                "generated_artifact": _select_generated_artifact(method_results),
                "generation_evidence": _aggregate_generation_evidence(
                    method_results,
                    policy=generation_policy_value,
                ),
                "knowledge_summary": _aggregate_knowledge_summaries(method_results),
                "token_usage_summary": _aggregate_token_usage(method_results),
                "agent_observation_count": sum(
                    payload.get("agent_observation_count", 0)
                    for payload in method_results.values()
                ),
                "preferred_method": None,
                "reflection": reflection_payload,
                "cross_validation": cross_validation,
                "comparison_outputs": comparison_outputs,
            })
            generation_policy_errors = {
                target_id: dict(payload.get("generation_policy_error") or {})
                for target_id, payload in method_results.items()
                if payload.get("generation_policy_error")
            }
            if generation_policy_errors:
                result_data["generation_policy_error"] = {
                    "reason": "synthesis_evidence_missing",
                    "targets": generation_policy_errors,
                }
            if result_data.get("recovery_attempts"):
                result_data["intra_run_learning"] = _aggregate_intra_run_learning(
                    method_results
                )
            aggregated_blockers = _aggregate_blocker_details(method_results)
            if aggregated_blockers is not None:
                result_data["blocker_details"] = aggregated_blockers
            if _only_certified_semantic_composition_failures(method_results):
                result_data["expected_honest_block"] = True
            result_data["learning"] = summarize_task_learning(
                result_data,
                task_kind="pricing",
            )
            result_data["failures"] = _aggregate_failures(result_data)
        else:
            single_execution_target = (
                comparison_targets[0]
                if len(comparison_targets) == 1
                else None
            )
            single_declared_target = (
                single_execution_target
                if single_execution_target is not None
                and single_execution_target.contract.explicit
                else None
            )
            preferred_method = (
                single_declared_target.preferred_method
                if single_declared_target is not None
                else (construct_methods[0] if construct_methods else None)
            )
            single_target_metadata = (
                {
                    "comparison_target": single_declared_target.target_id,
                    "comparison_target_contract": (
                        single_declared_target.contract.to_payload()
                    ),
                }
                if single_declared_target is not None
                else {}
            )
            build_kwargs = {
                "description": description,
                "instrument_type": instrument_type,
                "request_metadata": {
                    **base_request_metadata,
                    **single_target_metadata,
                    **(
                        {"preferred_method": preferred_method}
                        if preferred_method is not None
                        else {}
                    ),
                },
                "model": model,
                "market_state": market_state,
                "max_retries": max_retries,
                "validation": validation,
                "force_rebuild": force_rebuild,
                "fresh_build": fresh_build,
                "generation_policy": generation_policy_value.value,
            }
            if semantic_contract is not None:
                build_kwargs["semantic_contract"] = semantic_contract
            if computational_problem_report is not None and comparison_targets:
                target_payload = computational_problem_report.target_payload(
                    comparison_targets[0].target_id
                )
                if target_payload is not None:
                    build_kwargs["request_metadata"]["computational_problem_target"] = target_payload
            if preferred_method is not None:
                build_kwargs["preferred_method"] = preferred_method
            if task.get("cross_validate") and comparison_targets:
                build_kwargs["comparison_target"] = comparison_targets[0].target_id
            semantic_composition_result = (
                _physical_bermudan_method_composition_result(
                    semantic_contract,
                    single_execution_target,
                    generation_policy=generation_policy_value,
                )
                if single_execution_target is not None
                else None
            )
            result = (
                semantic_composition_result
                if semantic_composition_result is not None
                else build_fn(**build_kwargs)
            )
            payload = _build_result_payload(
                result,
                preferred_method=preferred_method,
                comparison_target_contract=(
                    single_declared_target.contract
                    if single_declared_target is not None
                    else None
                ),
                generation_policy=generation_policy_value,
            )
            target_id = (
                comparison_targets[0].target_id
                if comparison_targets
                else str(task_id)
            )
            if semantic_composition_result is not None:
                recovery_record = None
            else:
                result, payload, recovery_record = _maybe_retry_with_intra_run_learning(
                    build_fn=build_fn,
                    build_kwargs=build_kwargs,
                    initial_result=result,
                    initial_payload=payload,
                    target_id=target_id,
                    preferred_method=preferred_method,
                    reference_target=False,
                    task_kind="pricing",
                    instrument_type=instrument_type,
                    recovery_mode=recovery_mode_value,
                    comparison_target_contract=(
                        single_declared_target.contract
                        if single_declared_target is not None
                        else None
                    ),
                )
            if recovery_record is not None:
                result_data.setdefault("recovery_attempts", []).append(recovery_record)
            if (
                single_declared_target is not None
                and getattr(result, "success", False)
                and getattr(result, "payoff_cls", None) is not None
            ):
                artifact_binding = _comparison_target_binding_report(
                    single_declared_target,
                    result,
                )
                payload["artifact_binding"] = artifact_binding
                if artifact_binding["status"] not in _BOUND_ARTIFACT_STATUSES:
                    payload["success"] = False
                    binding_codes = [
                        str(failure.get("code") or "target_binding_mismatch")
                        for failure in artifact_binding.get("failures") or ()
                    ]
                    payload.setdefault("failures", []).insert(
                        0,
                        "Explicit comparison target artifact mismatch: "
                        + ", ".join(binding_codes),
                    )
            elapsed = timer() - t0
            runtime_contract_result = dict(runtime_contract)
            runtime_contract_result["trace_identifier"] = getattr(result, "platform_request_id", None)
            runtime_contract_result["trace_path"] = getattr(result, "platform_trace_path", None)
            runtime_contract_result["analytical_trace_path"] = getattr(result, "analytical_trace_path", None)
            runtime_contract_result["analytical_trace_text_path"] = getattr(result, "analytical_trace_text_path", None)
            result_data.update({
                **payload,
                "generation_evidence": _aggregate_generation_evidence(
                    {target_id: payload},
                    policy=generation_policy_value,
                ),
                "elapsed_seconds": round(elapsed, 1),
                "preferred_method": preferred_method,
                "runtime_contract": runtime_contract_result,
            })
            if _only_certified_semantic_composition_failures(
                {target_id: payload}
            ):
                result_data["expected_honest_block"] = True
            if result_data.get("success"):
                try:
                    result_data.update(
                        _capture_task_pricing_snapshot(
                            payoff_cls=getattr(result, "payoff_cls", None),
                            spec_schema=None,
                            market_state=market_state,
                            spec_overrides=task_benchmark_spec_overrides,
                            price_fn=price_fn,
                        )
                    )
                except Exception as exc:
                    result_data.setdefault("warnings", []).append(
                        f"task_pricing_snapshot_failed: {exc}"
                    )
            result_data["learning"] = summarize_task_learning(
                result_data,
                task_kind="pricing",
            )
            result_data["failures"] = _aggregate_failures(result_data)
        display_outcome_class = task_result_outcome_class(result_data)
        display_passed_expectation = task_result_passed_expectation(
            {**result_data, "outcome_class": display_outcome_class}
        )
        if result_data.get("success"):
            status = "OK"
        elif display_passed_expectation and display_outcome_class == "honest_block":
            status = "HONEST_BLOCK"
        elif display_passed_expectation:
            status = "EXPECTATION_OK"
        else:
            status = "FAIL"
        print(
            f"  [{status}] {elapsed:.1f}s, llm_generation_attempts={result_data.get('attempts', 0)}, "
            f"confidence={result_data.get('gap_confidence', 0):.0%}"
        )
    except ExpectedTaskHonestBlock as exc:
        elapsed = timer() - t0
        details = dict(exc.details)
        summary = str(details.get("summary") or details.get("reason") or "Expected honest block.")
        result_data.update({
            "success": False,
            "elapsed_seconds": round(elapsed, 1),
            "attempts": 0,
            "gap_confidence": 1.0,
            "expected_honest_block": True,
            "blocker_details": details,
            "error": summary,
            "failures": [summary],
        })
        result_data["learning"] = summarize_task_learning(
            result_data,
            task_kind="pricing",
        )
        display_outcome_class = task_result_outcome_class(result_data)
        display_passed_expectation = task_result_passed_expectation(
            {**result_data, "outcome_class": display_outcome_class}
        )
        if display_passed_expectation and display_outcome_class == "honest_block":
            status = "HONEST_BLOCK"
        elif display_passed_expectation:
            status = "EXPECTATION_OK"
        else:
            status = "FAIL"
        print(
            f"  [{status}] {elapsed:.1f}s, llm_generation_attempts=0, "
            f"confidence={result_data.get('gap_confidence', 0):.0%}"
        )
    except GenerationPolicyError as exc:
        elapsed = timer() - t0
        result_data.update({
            "success": False,
            "elapsed_seconds": round(elapsed, 1),
            "attempts": 0,
            "gap_confidence": 1.0,
            "error": str(exc),
            "failures": [str(exc)],
            "generation_policy_error": {
                "reason": exc.reason,
                "message": str(exc),
            },
        })
        print(f"  [GENERATION POLICY] {elapsed:.1f}s: {exc}")
    except TaskContractError as exc:
        elapsed = timer() - t0
        result_data.update({
            "success": False,
            "elapsed_seconds": round(elapsed, 1),
            "error": str(exc),
            "failures": [exc.message],
            "task_contract_error": {
                "code": exc.code,
                "message": exc.message,
                "explanation": exc.explanation,
                "suggestion": exc.suggestion,
            },
        })
        print(f"  [INVALID TASK] {elapsed:.1f}s: {exc.message}")
    except Exception as exc:
        elapsed = timer() - t0
        result_data.update({
            "success": False,
            "elapsed_seconds": round(elapsed, 1),
            "error": str(exc)[:200],
        })
        print(f"  [ERROR] {elapsed:.1f}s: {type(exc).__name__}: {str(exc)[:100]}")

    result_data["run_completed_at"] = now_fn().isoformat()
    result_data["outcome_class"] = task_result_outcome_class(result_data)
    result_data["passed_expectation"] = task_result_passed_expectation(result_data)

    try:
        persist_root = task_run_storage_root or ROOT
        persist_layout = task_run_storage_layout if task_run_storage_root is not None else "repo"
        persisted = persist_task_run_record(
            task,
            result_data,
            root=persist_root,
            storage_layout=persist_layout,
        )
        result_data["task_run_history_path"] = persisted["history_path"]
        result_data["task_run_latest_path"] = persisted["latest_path"]
        result_data["task_run_latest_index_path"] = persisted["latest_index_path"]
        result_data["task_diagnosis_packet_path"] = persisted.get("diagnosis_packet_path")
        result_data["task_diagnosis_dossier_path"] = persisted.get("diagnosis_dossier_path")
        result_data["task_diagnosis_latest_packet_path"] = persisted.get("latest_diagnosis_packet_path")
        result_data["task_diagnosis_latest_dossier_path"] = persisted.get("latest_diagnosis_dossier_path")
        result_data["task_diagnosis_headline"] = persisted.get("diagnosis_headline")
        result_data["task_diagnosis_failure_bucket"] = persisted.get("diagnosis_failure_bucket")
        result_data["task_diagnosis_decision_stage"] = persisted.get("diagnosis_decision_stage")
        result_data["task_diagnosis_next_action"] = persisted.get("diagnosis_next_action")
        result_data["task_diagnosis_persist_error"] = persisted.get("diagnosis_persist_error")
        result_data["task_diagnosis_persist_skipped"] = persisted.get("diagnosis_persist_skipped")
        if persisted.get("diagnosis_failure_bucket"):
            result_data["failure_bucket"] = persisted.get("diagnosis_failure_bucket")
        if persisted.get("diagnosis_headline"):
            result_data["diagnosis_headline"] = persisted.get("diagnosis_headline")
        if persisted.get("diagnosis_decision_stage"):
            result_data["diagnosis_decision_stage"] = persisted.get("diagnosis_decision_stage")
        if persisted.get("diagnosis_next_action"):
            result_data["diagnosis_next_action"] = persisted.get("diagnosis_next_action")
    except Exception as exc:
        result_data["task_run_persist_error"] = str(exc)[:200]

    return result_data


def _validate_task_market_assertions(
    task: dict,
    market_context: dict[str, Any],
) -> None:
    """Validate task-level market assertions against the resolved market context."""
    assertions = task.get("market_assertions") or {}
    if not assertions:
        return

    errors: list[str] = []
    available_capabilities = set(market_context.get("available_capabilities", ()))
    required = assertions.get("requires") or ()
    for capability in required:
        if capability not in available_capabilities:
            errors.append(f"missing asserted capability: {capability}")

    selected = assertions.get("selected") or {}
    actual_selected = market_context.get("selected_components", {})
    for key, expected in selected.items():
        actual = actual_selected.get(key)
        if actual != expected:
            errors.append(
                f"selected component mismatch for {key}: expected {expected!r}, got {actual!r}"
            )

    selected_curve_names = assertions.get("selected_curve_names") or {}
    actual_curve_names = market_context.get("selected_curve_names", {})
    for key, expected in selected_curve_names.items():
        actual = actual_curve_names.get(key)
        if actual != expected:
            errors.append(
                f"selected curve name mismatch for {key}: expected {expected!r}, got {actual!r}"
            )

    if errors:
        raise ValueError("; ".join(errors))


def _validate_task_contract(
    task: dict,
    instrument_type: str | None,
    construct_methods: list[str],
) -> None:
    """Fail early when a task spec does not make sense for the pricing runner."""
    construct = task.get("construct")
    if isinstance(construct, str):
        normalized_construct = construct.strip().lower()
    else:
        normalized_construct = None

    if normalized_construct not in {"framework", "infrastructure", "experience"}:
        return

    market_spec = task.get("market") or {}
    selected_market_keys = sorted(key for key, value in market_spec.items() if value is not None)
    cross_validate = task.get("cross_validate") or {}
    external_targets = list(cross_validate.get("external") or ())
    internal_targets = list(cross_validate.get("internal") or ())

    explanation_parts = [
        "This task describes framework or meta-development work rather than pricing a concrete instrument build.",
        "The pricing task runner only supports concrete pricing/comparison tasks over a priceable instrument and method family.",
    ]
    if instrument_type is not None:
        explanation_parts.append(
            f"The current heuristic instrument hint `{instrument_type}` comes from the title text, but that does not make the task a concrete pricing request."
        )
    if selected_market_keys:
        explanation_parts.append(
            "The declared market context "
            f"({', '.join(selected_market_keys)}) is therefore not a coherent requirement for this runner."
        )
    if internal_targets or external_targets:
        explanation_parts.append(
            "Its cross-validation targets "
            f"(internal={internal_targets or []}, external={external_targets or []}) describe framework evaluation, not direct pricing output comparison."
        )

    suggestion = (
        "Route this through a dedicated framework-eval harness, or rewrite it as a concrete pricing/comparison task with a specific instrument, methods, and coherent market inputs."
    )
    raise TaskContractError(
        code="framework_task_not_priceable",
        message=f"Task {task.get('id', '<unknown>')} does not make sense as a pricing-task run.",
        explanation=" ".join(explanation_parts),
        suggestion=suggestion,
    )


def _task_construct_methods(task: dict) -> list[str]:
    """Normalize known construct method hints from TASKS metadata."""
    construct = task.get("construct")
    if construct is None:
        return []
    raw_methods = construct if isinstance(construct, (list, tuple)) else [construct]
    normalized: list[str] = []
    seen: set[str] = set()
    for item in raw_methods:
        method = normalize_method(str(item))
        if not is_known_method(method):
            continue
        if method in seen:
            continue
        normalized.append(method)
        seen.add(method)
    return normalized


def _task_comparison_targets(
    task: dict,
    construct_methods: list[str],
) -> list[ComparisonBuildTarget]:
    """Resolve concrete comparison targets from TASKS metadata."""
    from trellis.agent.assembly_tools import build_comparison_harness_plan

    harness_plan = build_comparison_harness_plan(task)
    if harness_plan.targets:
        return [
            ComparisonBuildTarget(
                contract=target.contract,
                is_reference=target.is_reference,
                relation=target.relation,
            )
            for target in harness_plan.targets
        ]

    return [
        ComparisonBuildTarget(
            contract=ComparisonTargetContract(
                target_id=method,
                method=method,
                contract_id=f"comparison-target:{task.get('id', 'task')}:{method}:v1",
                resolution_source="legacy_construct_method",
                explicit=False,
            )
        )
        for method in construct_methods
    ]


def _preferred_method_for_target(target_id: str, construct_methods: list[str]) -> str:
    """Map a concrete cross-validation target to a canonical method family."""
    normalized_target = normalize_method(target_id)
    if normalized_target in {"analytical", "rate_tree", "monte_carlo", "pde_solver", "fft_pricing"}:
        return normalized_target

    explicit_patterns = (
        ("recursive", "copula"),
        ("analytical", "analytical"),
        ("tree", "rate_tree"),
        ("lattice", "rate_tree"),
        ("pde", "pde_solver"),
        ("psor", "pde_solver"),
        ("mc", "monte_carlo"),
        ("monte", "monte_carlo"),
        ("lsm", "monte_carlo"),
        ("dual", "monte_carlo"),
        ("mesh", "monte_carlo"),
        ("stochastic", "monte_carlo"),
        ("fft", "fft_pricing"),
        ("cos", "fft_pricing"),
        ("garman", "analytical"),
        ("gk", "analytical"),
        ("turnbull", "analytical"),
        ("wakeman", "analytical"),
        ("black", "analytical"),
        ("jamshidian", "analytical"),
        ("rubinstein", "analytical"),
    )
    lower = target_id.lower()
    for pattern, method in explicit_patterns:
        if pattern in lower:
            return method

    if len(construct_methods) == 1:
        return construct_methods[0]
    return "analytical"


def _blocked_result_for_repair_packet(
    target_id: str,
    repair_packet: Mapping[str, Any],
    *,
    preferred_method: str | None = None,
    generation_policy: str | GenerationPolicy = GenerationPolicy.DETERMINISTIC_ALLOWED,
):
    """Return a BuildResult-like blocked result for unsupported target primitives."""
    summary = str(repair_packet.get("summary") or "Unsupported comparison target").strip()
    packet_type = str(repair_packet.get("packet_type") or "repair_packet").strip()
    failure = f"{packet_type}: {summary}" if packet_type else summary
    return SimpleNamespace(
        payoff_cls=None,
        success=False,
        attempts=0,
        failures=[failure],
        code="",
        gap_confidence=1.0,
        knowledge_gaps=[packet_type] if packet_type else [],
        reflection={
            "skipped": True,
            "reason": "repair_packet",
        },
        agent_observations=[
            {
                "agent": "task_runtime",
                "kind": "repair_packet_block",
                "severity": "error",
                "message": failure,
                "details": {
                    "target_id": target_id,
                    "preferred_method": preferred_method,
                    "repair_packet": dict(repair_packet),
                },
            }
        ],
        knowledge_summary={},
        token_usage_summary={},
        platform_trace_path=None,
        platform_request_id=None,
        analytical_trace_path=None,
        analytical_trace_text_path=None,
        audit_record_path=None,
        generated_artifact=None,
        generation_evidence={
            "policy": normalize_generation_policy(generation_policy).value,
            "artifact_origin": ArtifactOrigin.NONE.value,
            "agent_synthesis_attempted": False,
            "agent_synthesis_observed": False,
        },
        blocker_details={
            "target_id": target_id,
            "preferred_method": preferred_method,
            "repair_packet": dict(repair_packet),
        },
        post_build_tracking={
            "active_flags": [],
            "events": [],
            "latest_phase": "repair_packet_block",
            "latest_status": "blocked",
        },
    )


def _physical_bermudan_method_composition_result(
    semantic_contract,
    target: ComparisonBuildTarget,
    *,
    generation_policy: str | GenerationPolicy,
):
    """Return an exact zero-attempt result for the known strict MC gap."""
    semantic_id = str(getattr(semantic_contract, "semantic_id", "") or "").strip()
    if semantic_id != "physical_bermudan_swaption":
        return None

    from trellis.agent.semantic_contracts import (
        UnsupportedSemanticMethodError,
        specialize_semantic_contract_for_method,
    )

    try:
        specialize_semantic_contract_for_method(
            semantic_contract,
            preferred_method=target.preferred_method,
        )
    except UnsupportedSemanticMethodError as exc:
        blocker_details = exc.to_blocker_details()
        return SimpleNamespace(
            payoff_cls=None,
            success=False,
            attempts=0,
            failures=[str(exc)],
            code="",
            gap_confidence=1.0,
            knowledge_gaps=["semantic_method_composition_gap"],
            reflection={
                "skipped": True,
                "reason": "semantic_method_composition_gap",
            },
            agent_observations=[
                {
                    "agent": "task_runtime",
                    "kind": "semantic_method_composition_gap",
                    "severity": "error",
                    "message": str(exc),
                    "details": {
                        "target_id": target.target_id,
                        **blocker_details,
                    },
                }
            ],
            knowledge_summary={},
            token_usage_summary={},
            intra_run_learning={},
            platform_trace_path=None,
            platform_request_id=None,
            analytical_trace_path=None,
            analytical_trace_text_path=None,
            audit_record_path=None,
            generated_artifact=None,
            generation_evidence={
                "policy": normalize_generation_policy(generation_policy).value,
                "artifact_origin": ArtifactOrigin.NONE.value,
                "agent_synthesis_attempted": False,
                "agent_synthesis_observed": False,
            },
            blocker_details=blocker_details,
            post_build_tracking={
                "active_flags": [],
                "events": [],
                "latest_phase": "semantic_method_composition_gap",
                "latest_status": "blocked",
            },
        )
    return None


def _description_for_comparison_target(
    base_description: str,
    target: ComparisonBuildTarget,
) -> str:
    """Augment a task description with a concrete comparison-target hint."""
    contract_payload = json.dumps(
        target.contract.to_payload(),
        default=str,
        sort_keys=True,
        separators=(",", ":"),
    )
    return (
        f"{base_description}\n\n"
        f"Implementation target: {target.target_id}\n"
        f"Preferred method family: {target.preferred_method}\n"
        f"Typed comparison-target contract: {contract_payload}\n"
        "The executable must exercise every declared variant and spec override. "
        "Declare the exercised artifact contract using the canonical shape "
        f"__trellis_comparison_bindings__ = "
        f"{{{json.dumps(target.target_id)}:{{\"target_contract\":"
        f"{contract_payload}}}}}."
    )


def _maybe_retry_with_intra_run_learning(
    *,
    build_fn: Callable[..., Any],
    build_kwargs: Mapping[str, Any],
    initial_result: Any,
    initial_payload: dict[str, Any],
    target_id: str,
    preferred_method: str | None,
    reference_target: bool,
    task_kind: str,
    instrument_type: str | None,
    recovery_mode: RecoveryMode,
    comparison_target_contract: ComparisonTargetContract | None = None,
) -> tuple[Any, dict[str, Any], dict[str, Any] | None]:
    """Retry one failed target with an ephemeral candidate-knowledge overlay."""
    candidate = build_knowledge_patch_candidate(
        target_id=target_id,
        preferred_method=preferred_method,
        instrument_type=instrument_type,
        recovery_mode=recovery_mode,
        payload=initial_payload,
    )
    if candidate is None:
        return initial_result, initial_payload, None
    if not candidate.retryable:
        record = _recovery_attempt_record(
            candidate,
            source_payload=initial_payload,
            decision="candidate_overlay_insufficient_contract",
            recovered=False,
            initial_build_kwargs=build_kwargs,
            error="candidate lacks enough structured repair evidence for retry",
        )
        initial_payload["recovery_attempts"] = [record]
        initial_payload["intra_run_learning"] = _payload_intra_run_learning(
            initial_payload,
            candidate=candidate,
            recovered=False,
            attempted=False,
            retry_attribution=record.get("retry_attribution"),
        )
        return initial_result, initial_payload, record
    if not _callable_accepts_keyword(build_fn, "knowledge_overlays"):
        record = _recovery_attempt_record(
            candidate,
            source_payload=initial_payload,
            decision="candidate_overlay_unavailable",
            recovered=False,
            initial_build_kwargs=build_kwargs,
            error="build function does not accept knowledge_overlays",
        )
        initial_payload["recovery_attempts"] = [record]
        initial_payload["intra_run_learning"] = _payload_intra_run_learning(
            initial_payload,
            candidate=candidate,
            recovered=False,
            attempted=False,
            retry_attribution=record.get("retry_attribution"),
        )
        return initial_result, initial_payload, record

    retry_kwargs = dict(build_kwargs)
    retry_metadata = dict(retry_kwargs.get("request_metadata") or {})
    retry_metadata["intra_run_learning_retry"] = {
        "attempt": 1,
        "target_id": target_id,
        "candidate_id": candidate.candidate_id,
        "patch_type": candidate.patch_type,
        "recovery_mode": recovery_mode.value,
        "contract_completeness": candidate.contract_completeness,
        "repair_obligation_count": len(candidate.repair_obligations),
    }
    retry_kwargs["request_metadata"] = retry_metadata
    retry_kwargs["knowledge_overlays"] = [candidate.to_payload()]

    record = _recovery_attempt_record(
        candidate,
        source_payload=initial_payload,
        decision="retry_with_candidate_knowledge",
        recovered=False,
        initial_build_kwargs=build_kwargs,
        retry_build_kwargs=retry_kwargs,
    )
    retry_metadata["intra_run_learning_retry"]["retry_attribution"] = dict(
        record.get("retry_attribution") or {}
    )
    try:
        retry_result = build_fn(**retry_kwargs)
    except Exception as exc:
        record["error"] = str(exc)[:300]
        initial_payload["recovery_attempts"] = [record]
        initial_payload["intra_run_learning"] = _payload_intra_run_learning(
            initial_payload,
            candidate=candidate,
            recovered=False,
            attempted=True,
            retry_attribution=record.get("retry_attribution"),
        )
        return initial_result, initial_payload, record

    retry_payload = _build_result_payload(
        retry_result,
        preferred_method=preferred_method,
        reference_target=reference_target,
        task_kind=task_kind,
        comparison_target_contract=comparison_target_contract,
        generation_policy=build_kwargs.get(
            "generation_policy",
            GenerationPolicy.DETERMINISTIC_ALLOWED.value,
        ),
    )
    retry_payload["attempts"] = int(initial_payload.get("attempts") or 0) + int(
        retry_payload.get("attempts") or 0
    )
    recovered = bool(retry_payload.get("success"))
    record["recovered"] = recovered
    _attach_retry_outcome_attribution(
        record,
        initial_payload=initial_payload,
        retry_payload=retry_payload,
    )
    retry_payload["recovery_attempts"] = [record]
    retry_payload["failures_before_recovery"] = list(initial_payload.get("failures") or [])
    retry_payload["reflection_before_recovery"] = dict(initial_payload.get("reflection") or {})
    retry_payload["intra_run_learning"] = _payload_intra_run_learning(
        retry_payload,
        candidate=candidate,
        recovered=recovered,
        attempted=True,
        retry_attribution=record.get("retry_attribution"),
    )
    return retry_result, retry_payload, record


def _callable_accepts_keyword(fn: Callable[..., Any], name: str) -> bool:
    """Return whether a callable can accept a named keyword argument."""
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return True
    for parameter in signature.parameters.values():
        if parameter.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if parameter.kind in {
            inspect.Parameter.KEYWORD_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        } and parameter.name == name:
            return True
    return False


def _recovery_attempt_record(
    candidate: KnowledgePatchCandidate,
    *,
    source_payload: Mapping[str, Any],
    decision: str,
    recovered: bool,
    initial_build_kwargs: Mapping[str, Any] | None = None,
    retry_build_kwargs: Mapping[str, Any] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """Build one serializable recovery-attempt record."""
    record = {
        "decision": decision,
        "candidate": candidate.to_payload(),
        "target_id": candidate.target_id,
        "recovery_mode": candidate.recovery_mode.value,
        "recovered": recovered,
        "retryable": candidate.retryable,
        "contract_completeness": candidate.contract_completeness,
        "skip_reasons": list(candidate.skip_reasons),
        "repair_obligations": list(candidate.repair_obligations),
        "source_failures": list(source_payload.get("failures") or []),
        "source_reflection": dict(source_payload.get("reflection") or {}),
        "retry_attribution": _retry_attribution_record(
            candidate,
            decision=decision,
            initial_build_kwargs=initial_build_kwargs,
            retry_build_kwargs=retry_build_kwargs,
        ),
    }
    if error:
        record["error"] = error
    return record


def _retry_attribution_record(
    candidate: KnowledgePatchCandidate,
    *,
    decision: str,
    initial_build_kwargs: Mapping[str, Any] | None,
    retry_build_kwargs: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Return machine-readable evidence that explains whether a retry learned."""
    changed_fields = _changed_retry_input_fields(
        initial_build_kwargs,
        retry_build_kwargs,
    )
    deterministic_input_changed = bool(changed_fields)
    has_contract_evidence = bool(candidate.structured_evidence or candidate.repair_obligations)
    contract_evidence_consumed = bool(
        decision == "retry_with_candidate_knowledge"
        and candidate.retryable
        and has_contract_evidence
        and deterministic_input_changed
    )
    if contract_evidence_consumed:
        attribution_kind = "contract_evidence_consumed"
    elif decision == "retry_with_candidate_knowledge":
        attribution_kind = "retry_without_contract_evidence"
    elif not candidate.retryable:
        attribution_kind = "candidate_not_retryable"
    else:
        attribution_kind = "candidate_not_applied"

    return {
        "attribution_kind": attribution_kind,
        "candidate_id": candidate.candidate_id,
        "target_id": candidate.target_id,
        "patch_type": candidate.patch_type,
        "decision": decision,
        "retryable": candidate.retryable,
        "deterministic_input_changed": deterministic_input_changed,
        "changed_input_fields": changed_fields,
        "contract_evidence_consumed": contract_evidence_consumed,
        "structured_evidence_count": len(candidate.structured_evidence),
        "repair_obligation_count": len(candidate.repair_obligations),
        "contract_completeness": candidate.contract_completeness,
        "source_roles": list(candidate.source_roles),
        "skip_reasons": list(candidate.skip_reasons),
    }


def _changed_retry_input_fields(
    initial_build_kwargs: Mapping[str, Any] | None,
    retry_build_kwargs: Mapping[str, Any] | None,
) -> list[str]:
    """Return stable names of build inputs changed by an assisted retry."""
    if retry_build_kwargs is None:
        return []

    initial = dict(initial_build_kwargs or {})
    retry = dict(retry_build_kwargs or {})
    changed: list[str] = []

    if retry.get("knowledge_overlays"):
        changed.append("knowledge_overlays")

    initial_metadata = dict(initial.get("request_metadata") or {})
    retry_metadata = dict(retry.get("request_metadata") or {})
    if initial_metadata != retry_metadata:
        if (
            "intra_run_learning_retry" in retry_metadata
            and "intra_run_learning_retry" not in initial_metadata
        ):
            changed.append("request_metadata.intra_run_learning_retry")
        else:
            changed.append("request_metadata")

    ignored = {"knowledge_overlays", "request_metadata"}
    for key in sorted((set(initial) | set(retry)) - ignored):
        if initial.get(key) is retry.get(key):
            continue
        if initial.get(key) != retry.get(key):
            changed.append(str(key))
    return _unique_strings(changed)


def _attach_retry_outcome_attribution(
    record: dict[str, Any],
    *,
    initial_payload: Mapping[str, Any],
    retry_payload: Mapping[str, Any],
) -> None:
    """Attach the observed effect of the retry to an existing attempt record."""
    retry_attribution = dict(record.get("retry_attribution") or {})
    retry_attribution["outcome_change"] = {
        "success_changed": bool(initial_payload.get("success")) != bool(
            retry_payload.get("success")
        ),
        "failures_changed": list(initial_payload.get("failures") or []) != list(
            retry_payload.get("failures") or []
        ),
        "payoff_class_changed": str(initial_payload.get("payoff_class") or "") != str(
            retry_payload.get("payoff_class") or ""
        ),
        "initial_success": bool(initial_payload.get("success")),
        "retry_success": bool(retry_payload.get("success")),
        "initial_attempts": int(initial_payload.get("attempts") or 0),
        "attempts_after_retry": int(retry_payload.get("attempts") or 0),
    }
    record["retry_attribution"] = retry_attribution


def _payload_intra_run_learning(
    payload: Mapping[str, Any],
    *,
    candidate: KnowledgePatchCandidate,
    recovered: bool,
    attempted: bool,
    retry_attribution: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge retry candidate metadata into a payload-local learning summary."""
    existing = dict(payload.get("intra_run_learning") or {})
    attribution = dict(retry_attribution or {})
    existing.update(
        {
            "overlay_retry_count": 1 if attempted else 0,
            "overlay_candidate_count": 1,
            "candidate_id": candidate.candidate_id,
            "patch_type": candidate.patch_type,
            "target_id": candidate.target_id,
            "retryable": candidate.retryable,
            "contract_completeness": candidate.contract_completeness,
            "skip_reasons": list(candidate.skip_reasons),
            "repair_obligation_count": len(candidate.repair_obligations),
            "recovered": recovered,
            "retry_attribution": attribution,
            "retry_attribution_kind": str(attribution.get("attribution_kind") or ""),
            "contract_evidence_consumed": bool(
                attribution.get("contract_evidence_consumed")
            ),
            "deterministic_input_changed": bool(
                attribution.get("deterministic_input_changed")
            ),
        }
    )
    return existing


def _build_result_payload(
    result: Any,
    *,
    preferred_method: str | None = None,
    reference_target: bool = False,
    task_kind: str = "pricing",
    comparison_target_contract: ComparisonTargetContract | None = None,
    generation_policy: str | GenerationPolicy = GenerationPolicy.DETERMINISTIC_ALLOWED,
) -> dict[str, Any]:
    """Project a BuildResult-like object into a stable task result payload."""
    from trellis.agent.task_run_store import summarize_task_learning

    build_observability = _trace_observability(
        getattr(result, "platform_trace_path", None)
    )
    generation_evidence = generation_evidence_from_result(
        result,
        default_policy=generation_policy,
    )
    normalized_generation_policy = normalize_generation_policy(generation_policy)
    synthesis_proof_missing = bool(
        result.success
        and normalized_generation_policy
        is GenerationPolicy.BUILDER_SYNTHESIS_REQUIRED
        and not generation_evidence.get("agent_synthesis_observed")
    )
    result_failures = list(result.failures[:3])
    if synthesis_proof_missing:
        result_failures.insert(
            0,
            "Builder synthesis was required, but the build returned no observed model-generated source evidence.",
        )
    payload = {
        "success": bool(result.success) and not synthesis_proof_missing,
        "attempts": result.attempts,
        "gap_confidence": result.gap_confidence,
        "knowledge_gaps": result.knowledge_gaps,
        "payoff_class": result.payoff_cls.__name__ if result.payoff_cls else None,
        "preferred_method": preferred_method,
        "reference_target": reference_target,
        "comparison_target_contract": dict(
            getattr(result, "comparison_target_contract", {}) or {}
        ),
        "requested_comparison_target_contract": (
            comparison_target_contract.to_payload()
            if comparison_target_contract is not None
            else {}
        ),
        "execution_binding": dict(getattr(result, "execution_binding", {}) or {}),
        "comparison_binding_evidence_source": str(
            getattr(result, "comparison_binding_evidence_source", "") or ""
        ),
        "validation_binding_evidence_source": str(
            getattr(result, "validation_binding_evidence_source", "") or ""
        ),
        "selected_method": getattr(result, "selected_method", None),
        "selected_route_id": getattr(result, "selected_route_id", None),
        "selected_route_family": getattr(result, "selected_route_family", None),
        "selected_backend_binding_id": getattr(
            result, "selected_backend_binding_id", None
        ),
        "selected_validation_bundle_id": getattr(
            result, "selected_validation_bundle_id", None
        ),
        "selected_semantic_axes": dict(
            getattr(result, "selected_semantic_axes", {}) or {}
        ),
        "failures": result_failures[:3],
        "agent_observation_count": len(getattr(result, "agent_observations", []) or []),
        "agent_observations": list(getattr(result, "agent_observations", []) or []),
        "knowledge_summary": dict(getattr(result, "knowledge_summary", {}) or {}),
        "token_usage_summary": dict(getattr(result, "token_usage_summary", {}) or {}),
        "intra_run_learning": dict(getattr(result, "intra_run_learning", {}) or {}),
        "platform_trace_path": getattr(result, "platform_trace_path", None),
        "platform_request_id": getattr(result, "platform_request_id", None),
        "analytical_trace_path": getattr(result, "analytical_trace_path", None),
        "analytical_trace_text_path": getattr(result, "analytical_trace_text_path", None),
        "audit_record_path": getattr(result, "audit_record_path", None),
        "generated_artifact": _generated_artifact_from_result(result),
        "generation_evidence": generation_evidence,
        "build_observability": build_observability,
        "agent_cycle": dict(build_observability.get("agent_cycle") or {}),
        "blocker_details": getattr(result, "blocker_details", None),
        "post_build_tracking": dict(getattr(result, "post_build_tracking", {}) or {}),
        "reflection": {
            key: value
            for key, value in result.reflection.items()
            if key in (
                "lessons_attributed",
                "lesson_captured",
                "lesson_contract",
                "lesson_promotion_outcome",
                "gaps_identified",
                "cookbook_enriched",
                "cookbook_candidate_saved",
                "promotion_candidate_saved",
                "knowledge_trace_saved",
                "knowledge_gap_log_saved",
                "decomposition_saved",
                "distill_run",
                "skipped",
                "reason",
                "policy_reasons",
                "error",
                "token_budget_exceeded",
            )
        },
    }
    if synthesis_proof_missing:
        payload["generation_policy_error"] = {
            "reason": "synthesis_evidence_missing",
            "message": result_failures[0],
        }
    payload["artifacts"] = _artifacts_from_payload(payload)
    payload["learning"] = summarize_task_learning(payload, task_kind=task_kind)
    return payload


def _aggregate_failures(result: Mapping[str, Any]) -> list[str]:
    """Collect failure messages from the top-level result and nested method runs."""
    failures: list[str] = []

    def _append(value: Any, *, prefix: str | None = None) -> None:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            failures.append(f"{prefix}: {text}" if prefix else text)
            return
        if isinstance(value, Mapping):
            text = json.dumps(value, default=str, sort_keys=True)
            if text and text != "{}":
                failures.append(f"{prefix}: {text}" if prefix else text)
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                _append(item, prefix=prefix)

    _append(result.get("error"))
    _append(result.get("failures"))
    _append(result.get("blocker_details"))

    cross_validation = result.get("cross_validation")
    if isinstance(cross_validation, Mapping):
        status = str(cross_validation.get("status") or "").strip()
        if status and status != "passed":
            failures.append(f"cross_validation status: {status}")

    method_results = result.get("method_results")
    if isinstance(method_results, Mapping):
        for method_id, payload in method_results.items():
            if not isinstance(payload, Mapping):
                continue
            prefix = str(method_id)
            _append(payload.get("error"), prefix=prefix)
            _append(payload.get("failures"), prefix=prefix)
            _append(payload.get("blocker_details"), prefix=prefix)
            method_cross_validation = payload.get("cross_validation")
            if isinstance(method_cross_validation, Mapping):
                status = str(method_cross_validation.get("status") or "").strip()
                if status and status != "passed":
                    failures.append(f"{prefix}: cross_validation status: {status}")

    unique = _unique_strings(failures)
    if not unique and not bool(result.get("success")):
        return ["failure details unavailable"]
    return unique


def _artifacts_from_payload(payload: dict[str, Any]) -> dict[str, list[str]]:
    """Collect stable artifact references from one build payload."""
    reflection = payload.get("reflection") or {}
    generated_artifact = dict(payload.get("generated_artifact") or {})
    return {
        "platform_request_ids": _unique_strings([payload.get("platform_request_id")]),
        "platform_trace_paths": _unique_strings([payload.get("platform_trace_path")]),
        "analytical_trace_paths": _unique_strings([payload.get("analytical_trace_path")]),
        "analytical_trace_text_paths": _unique_strings(
            [payload.get("analytical_trace_text_path")]
        ),
        "audit_record_paths": _unique_strings([payload.get("audit_record_path")]),
        "knowledge_trace_paths": _unique_strings([reflection.get("knowledge_trace_saved")]),
        "cookbook_candidate_paths": _unique_strings([reflection.get("cookbook_candidate_saved")]),
        "promotion_candidate_paths": _unique_strings([reflection.get("promotion_candidate_saved")]),
        "knowledge_gap_log_paths": _unique_strings([reflection.get("knowledge_gap_log_saved")]),
        "generated_module_paths": _unique_strings([generated_artifact.get("module_path")]),
        "generated_file_paths": _unique_strings([generated_artifact.get("file_path")]),
    }


def _aggregate_artifacts(method_payloads: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Merge artifact references across comparison-target payloads."""
    return {
        "platform_request_ids": _unique_strings(
            payload.get("artifacts", {}).get("platform_request_ids", ())
            for payload in method_payloads.values()
        ),
        "platform_trace_paths": _unique_strings(
            payload.get("artifacts", {}).get("platform_trace_paths", ())
            for payload in method_payloads.values()
        ),
        "analytical_trace_paths": _unique_strings(
            payload.get("artifacts", {}).get("analytical_trace_paths", ())
            for payload in method_payloads.values()
        ),
        "analytical_trace_text_paths": _unique_strings(
            payload.get("artifacts", {}).get("analytical_trace_text_paths", ())
            for payload in method_payloads.values()
        ),
        "audit_record_paths": _unique_strings(
            payload.get("artifacts", {}).get("audit_record_paths", ())
            for payload in method_payloads.values()
        ),
        "knowledge_trace_paths": _unique_strings(
            payload.get("artifacts", {}).get("knowledge_trace_paths", ())
            for payload in method_payloads.values()
        ),
        "cookbook_candidate_paths": _unique_strings(
            payload.get("artifacts", {}).get("cookbook_candidate_paths", ())
            for payload in method_payloads.values()
        ),
        "promotion_candidate_paths": _unique_strings(
            payload.get("artifacts", {}).get("promotion_candidate_paths", ())
            for payload in method_payloads.values()
        ),
        "knowledge_gap_log_paths": _unique_strings(
            payload.get("artifacts", {}).get("knowledge_gap_log_paths", ())
            for payload in method_payloads.values()
        ),
        "generated_module_paths": _unique_strings(
            payload.get("artifacts", {}).get("generated_module_paths", ())
            for payload in method_payloads.values()
        ),
        "generated_file_paths": _unique_strings(
            payload.get("artifacts", {}).get("generated_file_paths", ())
            for payload in method_payloads.values()
        ),
    }


def _aggregate_intra_run_learning(
    method_payloads: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Merge intra-run learning summaries across comparison targets."""
    retry_targets: list[str] = []
    candidate_targets: list[str] = []
    candidate_ids: list[str] = []
    patch_types: list[str] = []
    recovered_targets: list[str] = []
    attribution_kinds: list[str] = []
    evidence_consumed_targets: list[str] = []
    input_changed_targets: list[str] = []
    for target_id, payload in method_payloads.items():
        if not isinstance(payload, Mapping):
            continue
        learning = payload.get("intra_run_learning")
        if not isinstance(learning, Mapping):
            continue
        target = str(learning.get("target_id") or target_id)
        candidate_targets.append(target)
        candidate_id = str(learning.get("candidate_id") or "").strip()
        if candidate_id:
            candidate_ids.append(candidate_id)
        patch_type = str(learning.get("patch_type") or "").strip()
        if patch_type:
            patch_types.append(patch_type)
        attribution_kind = str(learning.get("retry_attribution_kind") or "").strip()
        if attribution_kind:
            attribution_kinds.append(attribution_kind)
        if bool(learning.get("contract_evidence_consumed")):
            evidence_consumed_targets.append(target)
        if bool(learning.get("deterministic_input_changed")):
            input_changed_targets.append(target)
        if int(learning.get("overlay_retry_count") or 0) <= 0:
            continue
        retry_targets.append(target)
        if bool(learning.get("recovered")):
            recovered_targets.append(target)
    return {
        "overlay_retry_count": len(retry_targets),
        "overlay_candidate_count": len(_unique_strings(candidate_targets)),
        "retry_targets": _unique_strings(retry_targets),
        "candidate_targets": _unique_strings(candidate_targets),
        "candidate_ids": _unique_strings(candidate_ids),
        "patch_types": _unique_strings(patch_types),
        "retry_attribution_kinds": _unique_strings(attribution_kinds),
        "contract_evidence_consumed_targets": _unique_strings(evidence_consumed_targets),
        "deterministic_input_changed_targets": _unique_strings(input_changed_targets),
        "recovered_targets": _unique_strings(recovered_targets),
        "contract_evidence_consumed": bool(evidence_consumed_targets),
        "deterministic_input_changed": bool(input_changed_targets),
    }


def _aggregate_generation_evidence(
    method_payloads: Mapping[str, Mapping[str, Any]],
    *,
    policy: str | GenerationPolicy,
) -> dict[str, Any]:
    """Merge artifact origins and synthesis evidence across comparison targets."""
    origins: list[str] = []
    attempted = False
    observed = False
    for payload in method_payloads.values():
        if not isinstance(payload, Mapping):
            continue
        evidence = payload.get("generation_evidence")
        if not isinstance(evidence, Mapping):
            continue
        origin = str(evidence.get("artifact_origin") or "").strip()
        if origin and origin != ArtifactOrigin.NONE.value and origin not in origins:
            origins.append(origin)
        attempted = attempted or bool(evidence.get("agent_synthesis_attempted"))
        observed = observed or bool(evidence.get("agent_synthesis_observed"))
    return {
        "policy": normalize_generation_policy(policy).value,
        "artifact_origins": origins,
        "agent_synthesis_attempted": attempted,
        "agent_synthesis_observed": observed,
    }


def _select_generated_artifact(
    method_payloads: Mapping[str, Mapping[str, Any]],
    *,
    preferred_method: str | None = None,
) -> dict[str, Any]:
    """Choose the most relevant generated artifact from comparison-target payloads."""

    def _artifact_for(method_id: str | None) -> dict[str, Any]:
        if not method_id:
            return {}
        payload = method_payloads.get(method_id)
        if not isinstance(payload, Mapping):
            return {}
        artifact = payload.get("generated_artifact")
        return dict(artifact) if isinstance(artifact, Mapping) else {}

    preferred_artifact = _artifact_for(preferred_method)
    if preferred_artifact:
        return preferred_artifact

    for payload in method_payloads.values():
        if not isinstance(payload, Mapping):
            continue
        artifact = payload.get("generated_artifact")
        if not isinstance(artifact, Mapping) or not artifact:
            continue
        if bool(payload.get("reference_target")) and bool(payload.get("success")):
            return dict(artifact)

    for payload in method_payloads.values():
        if not isinstance(payload, Mapping):
            continue
        artifact = payload.get("generated_artifact")
        if isinstance(artifact, Mapping) and artifact and bool(payload.get("success")):
            return dict(artifact)

    for payload in method_payloads.values():
        if not isinstance(payload, Mapping):
            continue
        artifact = payload.get("generated_artifact")
        if isinstance(artifact, Mapping) and artifact:
            return dict(artifact)

    return {}


def _generated_artifact_from_result(result: Any) -> dict[str, Any]:
    """Return stable provenance for the payoff module executed by one build result."""
    payoff_cls = getattr(result, "payoff_cls", None)
    if payoff_cls is None:
        return {}

    module_name = str(getattr(payoff_cls, "__module__", "") or "").strip()
    if not module_name:
        return {}

    module = sys.modules.get(module_name)
    file_path = ""
    module_path = ""
    generated_code = str(getattr(result, "code", "") or "")
    code_hash = (
        hashlib.sha256(generated_code.encode("utf-8")).hexdigest()
        if generated_code
        else ""
    )
    if module is not None:
        module_file = getattr(module, "__file__", None)
        if module_file:
            resolved = Path(module_file).resolve()
            file_path = str(resolved)
            try:
                module_path = str(resolved.relative_to(ROOT)).replace("\\", "/")
            except ValueError:
                module_path = str(resolved)
            if not code_hash:
                try:
                    code_hash = hashlib.sha256(resolved.read_bytes()).hexdigest()
                except OSError:
                    code_hash = ""

    normalized_module_path = module_path.replace("\\", "/")
    normalized_file_path = file_path.replace("\\", "/")
    is_fresh_build = (
        "._fresh." in module_name
        or "/_fresh/" in normalized_module_path
        or "/_fresh/" in normalized_file_path
        or "/financepy_benchmarks/generated/" in normalized_module_path
        or "/financepy_benchmarks/generated/" in normalized_file_path
    )
    generation_evidence = generation_evidence_from_result(result)
    return {
        "module_name": module_name,
        "class_name": payoff_cls.__name__,
        "file_path": file_path,
        "module_path": module_path,
        "code_hash": code_hash,
        "is_fresh_build": is_fresh_build,
        "origin": generation_evidence["artifact_origin"],
        "generation_policy": generation_evidence["policy"],
        "agent_synthesis_attempted": generation_evidence[
            "agent_synthesis_attempted"
        ],
        "agent_synthesis_observed": generation_evidence[
            "agent_synthesis_observed"
        ],
        "execution_module_name": str(getattr(result, "execution_module_name", "") or ""),
        "execution_module_path": str(getattr(result, "execution_module_path", "") or ""),
        "execution_file_path": str(getattr(result, "execution_file_path", "") or ""),
        "admission_target_module_name": str(
            getattr(result, "admission_target_module_name", "") or ""
        ),
        "admission_target_module_path": str(
            getattr(result, "admission_target_module_path", "") or ""
        ),
        "admission_target_file_path": str(
            getattr(result, "admission_target_file_path", "") or ""
        ),
    }


def _load_generated_artifact_payoff(
    generated_artifact: Mapping[str, Any],
) -> tuple[type, SpecSchema | None]:
    """Load a generated payoff class from persisted artifact provenance."""
    from trellis.agent.builder import dynamic_import

    module_name = str(generated_artifact.get("module_name") or "").strip()
    class_name = str(generated_artifact.get("class_name") or "").strip()
    file_path_raw = str(generated_artifact.get("file_path") or "").strip()
    if not module_name or not class_name:
        raise ValueError("generated artifact provenance is missing module or class metadata")

    if file_path_raw:
        module = dynamic_import(Path(file_path_raw), module_name)
    else:
        module = import_module(module_name)

    payoff_cls = getattr(module, class_name, None)
    if payoff_cls is None:
        raise AttributeError(
            f"Generated artifact `{module_name}` does not export `{class_name}`"
        )
    spec_schema = _resolve_runtime_spec_schema(
        payoff_cls,
        _infer_spec_schema_from_module(module, payoff_cls),
    )
    return payoff_cls, spec_schema


def _aggregate_blocker_details(
    method_payloads: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Merge structured blocker details across comparison-target builds."""
    method_targets: list[str] = []
    blocker_codes: list[str] = []
    raw_blockers: list[str] = []
    report_summaries: list[str] = []
    report_blockers: list[dict[str, Any]] = []
    seen_report_blockers: set[str] = set()
    workflow_summaries: list[str] = []
    workflow_items: list[dict[str, Any]] = []
    seen_workflow_items: set[str] = set()
    reasons: list[str] = []
    semantic_families: list[str] = []
    requested_methods: list[str] = []
    available_capabilities: list[str] = []
    missing_capabilities: list[str] = []

    for method, payload in method_payloads.items():
        details = payload.get("blocker_details")
        if not isinstance(details, Mapping) or not details:
            continue
        method_targets.append(str(method))
        blocker_codes.extend(
            str(code).strip()
            for code in (details.get("blocker_codes") or ())
            if str(code).strip()
        )
        raw_blockers.extend(
            str(blocker).strip()
            for blocker in (details.get("blockers") or ())
            if str(blocker).strip()
        )
        blocker_report = details.get("blocker_report") or {}
        summary = str(blocker_report.get("summary") or "").strip()
        if summary:
            report_summaries.append(summary)
        for blocker in blocker_report.get("blockers") or ():
            if not isinstance(blocker, Mapping):
                continue
            normalized = dict(blocker)
            dedupe_key = json.dumps(normalized, sort_keys=True, default=str)
            if dedupe_key in seen_report_blockers:
                continue
            seen_report_blockers.add(dedupe_key)
            report_blockers.append(normalized)
        workflow = details.get("new_primitive_workflow") or {}
        workflow_summary = str(workflow.get("summary") or "").strip()
        if workflow_summary:
            workflow_summaries.append(workflow_summary)
        for item in workflow.get("items") or ():
            if not isinstance(item, Mapping):
                continue
            normalized = dict(item)
            dedupe_key = json.dumps(normalized, sort_keys=True, default=str)
            if dedupe_key in seen_workflow_items:
                continue
            seen_workflow_items.add(dedupe_key)
            workflow_items.append(normalized)
        reason = str(details.get("reason") or "").strip()
        if reason:
            reasons.append(reason)
        semantic_family = str(details.get("semantic_family") or "").strip()
        if semantic_family:
            semantic_families.append(semantic_family)
        requested_method = str(details.get("requested_method") or "").strip()
        if requested_method:
            requested_methods.append(requested_method)
        available_capabilities.extend(
            str(capability).strip()
            for capability in (details.get("available_capabilities") or ())
            if str(capability).strip()
        )
        missing_capabilities.extend(
            str(capability).strip()
            for capability in (details.get("missing_capabilities") or ())
            if str(capability).strip()
        )

    if not method_targets:
        return None

    aggregated: dict[str, Any] = {
        "method_targets": sorted(set(method_targets)),
    }
    if blocker_codes:
        aggregated["blocker_codes"] = _unique_strings(blocker_codes)
    if raw_blockers:
        aggregated["blockers"] = _unique_strings(raw_blockers)
    if report_blockers:
        aggregated["blocker_report"] = {
            "summary": "; ".join(_unique_strings(report_summaries)),
            "should_block": True,
            "blockers": report_blockers,
        }
    if workflow_items:
        aggregated["new_primitive_workflow"] = {
            "summary": "; ".join(_unique_strings(workflow_summaries)),
            "items": workflow_items,
        }
    if reasons:
        aggregated["reasons"] = _unique_strings(reasons)
    if semantic_families:
        aggregated["semantic_families"] = _unique_strings(semantic_families)
    if requested_methods:
        aggregated["requested_methods"] = _unique_strings(requested_methods)
    if available_capabilities:
        aggregated["available_capabilities"] = _unique_strings(
            available_capabilities
        )
    if missing_capabilities:
        aggregated["missing_capabilities"] = _unique_strings(
            missing_capabilities
        )
    return aggregated


def _only_certified_semantic_composition_failures(
    method_payloads: Mapping[str, Mapping[str, Any]],
) -> bool:
    """Return whether every failed lane is a deterministic composition gap."""
    failed_payloads = [
        payload
        for payload in method_payloads.values()
        if not bool(payload.get("success"))
    ]
    if not failed_payloads:
        return False
    for payload in failed_payloads:
        details = payload.get("blocker_details")
        if not isinstance(details, Mapping):
            return False
        if details.get("reason") != "semantic_method_composition_gap":
            return False
    return True


def _write_benchmark_sidecars(
    method_results: dict[str, dict[str, Any]],
    cross_validation: dict[str, Any],
) -> None:
    """Write benchmark sidecars alongside audit records after cross-validation. Non-blocking."""
    try:
        from pathlib import Path
        from trellis.agent.model_audit import write_benchmark_sidecar

        for payload in method_results.values():
            artifacts = dict(payload.get("artifacts") or {})
            for audit_path_str in artifacts.get("audit_record_paths") or []:
                if not audit_path_str:
                    continue
                audit_path = Path(audit_path_str)
                if not audit_path.exists():
                    continue
                try:
                    write_benchmark_sidecar(
                        audit_path,
                        comparison_status=str(cross_validation.get("status") or "unknown"),
                        prices=dict(cross_validation.get("prices") or {}),
                        deviations_pct=dict(cross_validation.get("deviations_pct") or {}),
                        reference_targets=list(
                            filter(None, [cross_validation.get("reference_target")])
                        ),
                    )
                except Exception:
                    pass
    except Exception:
        pass


def _record_promotion_candidates(
    *,
    task: dict[str, Any],
    instrument_type: str | None,
    market_context: dict[str, Any],
    live_results: dict[str, Any],
    method_results: dict[str, dict[str, Any]],
    cross_validation: dict[str, Any],
) -> dict[str, str]:
    """Persist successful fresh-build comparison routes as promotion candidates."""
    from trellis.agent.knowledge.promotion import record_promotion_candidate

    candidate_paths: dict[str, str] = {}
    for target_id, payload in method_results.items():
        live_result = live_results.get(target_id)
        if live_result is None or not payload.get("success"):
            continue
        generation_evidence = payload.get("generation_evidence")
        if not isinstance(generation_evidence, Mapping):
            continue
        if (
            generation_evidence.get("artifact_origin")
            != ArtifactOrigin.MODEL_GENERATED_SOURCE.value
            or not bool(generation_evidence.get("agent_synthesis_observed"))
        ):
            continue
        code = str(getattr(live_result, "code", "") or "").strip()
        if not code:
            continue
        payoff_cls = getattr(live_result, "payoff_cls", None)
        try:
            path = record_promotion_candidate(
                task_id=str(task.get("id") or ""),
                task_title=str(task.get("title") or ""),
                instrument_type=instrument_type,
                comparison_target=target_id,
                preferred_method=payload.get("preferred_method"),
                payoff_class=getattr(payoff_cls, "__name__", None),
                module_path=getattr(payoff_cls, "__module__", None),
                code=code,
                attempts=int(getattr(live_result, "attempts", payload.get("attempts", 0)) or 0),
                platform_request_id=payload.get("platform_request_id"),
                platform_trace_path=payload.get("platform_trace_path"),
                market_context=dict(market_context or {}),
                cross_validation=dict(cross_validation or {}),
                reference_target=bool(payload.get("reference_target")),
            )
        except Exception:
            continue
        if path:
            candidate_paths[target_id] = path
    return candidate_paths


def _payload_has_observed_model_synthesis(payload: Mapping[str, Any]) -> bool:
    """Return whether one build payload proves model-generated source."""
    evidence = payload.get("generation_evidence")
    return bool(
        isinstance(evidence, Mapping)
        and evidence.get("artifact_origin")
        == ArtifactOrigin.MODEL_GENERATED_SOURCE.value
        and evidence.get("agent_synthesis_observed")
    )


def _aggregate_knowledge_summaries(method_payloads: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Merge compact shared-knowledge summaries across comparison builds."""
    summaries = [
        payload.get("knowledge_summary") or {}
        for payload in method_payloads.values()
    ]
    if not summaries:
        return {}

    return {
        "principle_ids": _unique_strings(summary.get("principle_ids", ()) for summary in summaries),
        "lesson_ids": _unique_strings(summary.get("lesson_ids", ()) for summary in summaries),
        "lesson_titles": _unique_strings(summary.get("lesson_titles", ()) for summary in summaries),
        "cookbook_methods": _unique_strings(
            [summary.get("cookbook_method")] for summary in summaries
        ),
        "data_contracts": _unique_strings(summary.get("data_contracts", ()) for summary in summaries),
        "unresolved_primitives": _unique_strings(
            summary.get("unresolved_primitives", ()) for summary in summaries
        ),
        "retrieval_stages": _unique_strings(
            summary.get("retrieval_stages", ()) for summary in summaries
        ),
        "retrieval_sources": _unique_strings(
            summary.get("retrieval_sources", ()) for summary in summaries
        ),
        "selected_artifact_ids": _unique_strings(
            summary.get("selected_artifact_ids", ()) for summary in summaries
        ),
        "selected_artifact_titles": _unique_strings(
            summary.get("selected_artifact_titles", ()) for summary in summaries
        ),
        "selected_artifacts_by_audience": _aggregate_selected_artifacts_by_audience(summaries),
    }


def _aggregate_selected_artifacts_by_audience(
    summaries: list[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Merge audience-scoped selected-artifact records across comparison builds."""
    merged: dict[str, list[dict[str, Any]]] = {}
    seen: dict[str, set[tuple[str, str, str]]] = {}

    for summary in summaries:
        by_audience = dict(summary.get("selected_artifacts_by_audience") or {})
        for audience, artifacts in by_audience.items():
            if not isinstance(artifacts, list):
                continue
            audience_key = str(audience)
            bucket = merged.setdefault(audience_key, [])
            seen_bucket = seen.setdefault(audience_key, set())
            for artifact in artifacts:
                if not isinstance(artifact, Mapping):
                    continue
                normalized = dict(artifact)
                dedupe_key = (
                    str(normalized.get("id") or "").strip(),
                    str(normalized.get("title") or "").strip(),
                    str(normalized.get("kind") or "").strip(),
                )
                if dedupe_key in seen_bucket:
                    continue
                seen_bucket.add(dedupe_key)
                bucket.append(normalized)

    for audience, bucket in merged.items():
        merged[audience] = sorted(
            bucket,
            key=lambda item: (
                str(item.get("id") or ""),
                str(item.get("title") or ""),
                str(item.get("kind") or ""),
            ),
        )

    return merged


def _aggregate_token_usage(method_payloads: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Merge token-usage summaries across method-level build payloads."""
    aggregate = {
        "call_count": 0,
        "calls_with_usage": 0,
        "calls_without_usage": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "by_stage": {},
        "by_provider": {},
    }

    def _merge(bucket: dict[str, Any], incoming: dict[str, Any]) -> None:
        for key in (
            "call_count",
            "calls_with_usage",
            "calls_without_usage",
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
        ):
            bucket[key] += int(incoming.get(key, 0) or 0)

    for payload in method_payloads.values():
        summary = payload.get("token_usage_summary") or {}
        if not summary:
            continue
        _merge(aggregate, summary)
        for group_name in ("by_stage", "by_provider"):
            for group_key, group_summary in (summary.get(group_name) or {}).items():
                bucket = aggregate[group_name].setdefault(
                    group_key,
                    {
                        "call_count": 0,
                        "calls_with_usage": 0,
                        "calls_without_usage": 0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                    },
                )
                _merge(bucket, group_summary)
    return aggregate


def _unique_strings(values) -> list[str]:
    """Flatten nested iterables/scalars into a sorted unique string list."""
    flattened: list[str] = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            if value:
                flattened.append(value)
            continue
        if isinstance(value, (list, tuple, set)):
            flattened.extend(item for item in value if isinstance(item, str) and item)
    return sorted(set(flattened))


def _normalized_comparison_relations_for_task(
    comparison_targets: list[ComparisonBuildTarget],
    configured_targets: Mapping[str, Any],
) -> dict[str, str]:
    """Return normalized per-target comparison relations for one task run."""
    from trellis.agent.assembly_tools import normalize_comparison_relation

    configured_relations = configured_targets.get("relations") or {}
    default_relation = normalize_comparison_relation(
        configured_targets.get("relation"),
        default="within_tolerance",
    )
    resolved: dict[str, str] = {}
    for target in comparison_targets:
        if target.is_reference:
            continue
        relation = normalize_comparison_relation(target.relation)
        if relation is None and isinstance(configured_relations, Mapping):
            relation = normalize_comparison_relation(configured_relations.get(target.target_id))
        if relation is None:
            relation = default_relation
        if relation:
            resolved[target.target_id] = relation
    return resolved


_BOUND_ARTIFACT_STATUSES = frozenset(
    {
        "bound_unique_artifact",
        "bound_shared_variant",
        "bound_explicit_equivalence",
    }
)


def _comparison_result_binding_value(result: Any, name: str) -> Any:
    """Read one execution-binding value from a build result."""
    direct = getattr(result, name, None)
    if direct is not None and direct != "":
        return direct
    persisted_contract = getattr(result, "comparison_target_contract", None)
    if name == "selected_method" and isinstance(persisted_contract, Mapping):
        persisted_method = persisted_contract.get("method")
        if persisted_method:
            return persisted_method
    binding = getattr(result, "execution_binding", None)
    if isinstance(binding, Mapping):
        return binding.get(name)
    return None


def _comparison_artifact_identity(result: Any) -> tuple[str, dict[str, Any]]:
    """Return stable executable artifact identity for one build result."""
    artifact = _generated_artifact_from_result(result)
    module_name = str(artifact.get("module_name") or "").strip()
    class_name = str(artifact.get("class_name") or "").strip()
    code_hash = str(artifact.get("code_hash") or "").strip()
    identity = "::".join((module_name, class_name, code_hash))
    return identity, artifact


def _declared_class_target_binding(
    payoff_cls: type,
    contract: ComparisonTargetContract,
) -> dict[str, Any] | None:
    """Return a compatible class-level target binding declaration, if present."""
    declarations = getattr(payoff_cls, "__trellis_comparison_bindings__", None)
    declared_contract = declared_comparison_target_contract(
        declarations,
        contract.target_id,
    )
    if declared_contract is None or not comparison_target_contracts_compatible(
        contract,
        declared_contract,
    ):
        return None
    return {"target_contract": declared_contract.to_payload()}


def _variant_parameters_bound_by_spec_overrides(
    contract: ComparisonTargetContract,
) -> bool:
    """Return whether every variant coordinate is directly exercised by the spec."""
    variants = dict(contract.variant_parameters)
    overrides = dict(contract.spec_overrides)
    return bool(variants) and all(
        key in overrides and overrides[key] == value
        for key, value in variants.items()
    )


def _comparison_contract_execution_identity(
    contract: ComparisonTargetContract,
) -> dict[str, Any]:
    """Return target-name-independent executable semantics for equivalence checks."""
    return comparison_target_execution_identity(contract)


def _comparison_target_binding_report(
    target: ComparisonBuildTarget,
    result: Any,
) -> dict[str, Any]:
    """Check target contract against method/route/semantic build evidence."""
    contract = target.contract
    identity, artifact = _comparison_artifact_identity(result)
    selected_method = normalize_method(
        str(_comparison_result_binding_value(result, "selected_method") or "")
    )
    selected_route_id = str(
        _comparison_result_binding_value(result, "selected_route_id") or ""
    ).strip()
    selected_route_family = str(
        _comparison_result_binding_value(result, "selected_route_family") or ""
    ).strip()
    selected_backend_binding_id = str(
        _comparison_result_binding_value(result, "selected_backend_binding_id") or ""
    ).strip()
    selected_validation_bundle_id = str(
        _comparison_result_binding_value(result, "selected_validation_bundle_id")
        or ""
    ).strip()
    validation_binding_evidence_source = str(
        getattr(result, "validation_binding_evidence_source", "") or ""
    ).strip()
    selected_semantic_axes = _comparison_result_binding_value(
        result, "selected_semantic_axes"
    )
    actual_axes = (
        dict(selected_semantic_axes)
        if isinstance(selected_semantic_axes, Mapping)
        else {}
    )

    failures: list[dict[str, Any]] = []
    declaration = _declared_class_target_binding(result.payoff_cls, contract)
    if contract.explicit and declaration is None:
        failures.append(
            {
                "code": "missing_artifact_target_declaration",
                "field": "__trellis_comparison_bindings__",
                "expected": {
                    contract.target_id: {
                        "target_contract": contract.to_payload(),
                    }
                },
                "actual": {},
            }
        )

    def require_match(field: str, expected: str, actual: str) -> None:
        if not expected:
            return
        if not actual:
            failures.append(
                {
                    "code": f"missing_{field}_evidence",
                    "field": field,
                    "expected": expected,
                    "actual": actual,
                }
            )
        elif expected != actual:
            failures.append(
                {
                    "code": f"{field}_mismatch",
                    "field": field,
                    "expected": expected,
                    "actual": actual,
                }
            )

    require_match("method", contract.method, selected_method)
    require_match("route_id", contract.route_id, selected_route_id)
    require_match("route_family", contract.route_family, selected_route_family)
    require_match(
        "backend_binding_id",
        contract.backend_binding_id,
        selected_backend_binding_id,
    )
    require_match(
        "validation_bundle_id",
        contract.validation_bundle_id,
        selected_validation_bundle_id,
    )
    if (
        contract.validation_bundle_id
        and validation_binding_evidence_source != "executed_validation_bundle"
    ):
        failures.append(
            {
                "code": "validation_bundle_not_executed",
                "field": "validation_binding_evidence_source",
                "expected": "executed_validation_bundle",
                "actual": validation_binding_evidence_source,
            }
        )

    expected_axes = {
        key: value
        for key, value in {
            "payoff_family": contract.payoff_family,
            "exercise_style": contract.exercise_style,
            "model_family": contract.model_family,
            "observation_style": contract.observation_style,
            **dict(contract.semantic_axes),
        }.items()
        if value not in {None, ""}
    }
    for axis, expected in expected_axes.items():
        actual = actual_axes.get(axis)
        if actual in {None, ""}:
            failures.append(
                {
                    "code": "missing_semantic_axis_evidence",
                    "field": axis,
                    "expected": expected,
                    "actual": actual,
                }
            )
        elif actual != expected:
            failures.append(
                {
                    "code": "semantic_axis_mismatch",
                    "field": axis,
                    "expected": expected,
                    "actual": actual,
                }
            )

    persisted_contract = getattr(result, "comparison_target_contract", None)
    if not isinstance(persisted_contract, Mapping) or not persisted_contract:
        failures.append(
            {
                "code": "missing_target_contract_evidence",
                "field": "comparison_target_contract",
                "expected": contract.to_payload(),
                "actual": {},
            }
        )
    else:
        try:
            actual_contract_object = ComparisonTargetContract.from_payload(
                persisted_contract
            )
            actual_contract = actual_contract_object.to_payload()
        except (TypeError, ValueError) as exc:
            failures.append(
                {
                    "code": "malformed_target_contract_evidence",
                    "field": "comparison_target_contract",
                    "expected": contract.to_payload(),
                    "actual": str(exc),
                }
            )
        else:
            if not comparison_target_contracts_compatible(
                contract,
                actual_contract_object,
            ):
                failures.append(
                    {
                        "code": "target_contract_payload_mismatch",
                        "field": "comparison_target_contract",
                        "expected": contract.to_payload(),
                        "actual": actual_contract,
                    }
                )

    pending_variant_execution = False
    if contract.variant_parameters and declaration is None:
        if _variant_parameters_bound_by_spec_overrides(contract):
            pending_variant_execution = True
        else:
            failures.append(
                {
                    "code": "missing_variant_execution_evidence",
                    "field": "variant_parameters",
                    "expected": dict(contract.variant_parameters),
                    "actual": {},
                }
            )

    if failures:
        status = "unbound_artifact"
    elif pending_variant_execution:
        status = "pending_variant_execution"
    else:
        status = "bound_unique_artifact"
    return {
        "status": status,
        "target_contract": contract.to_payload(),
        "artifact": artifact,
        "artifact_identity": identity,
        "selected_method": selected_method,
        "selected_route_id": selected_route_id,
        "selected_route_family": selected_route_family,
        "selected_backend_binding_id": selected_backend_binding_id,
        "selected_validation_bundle_id": selected_validation_bundle_id,
        "selected_semantic_axes": actual_axes,
        "binding_declaration": declaration,
        "comparison_binding_evidence_source": str(
            getattr(result, "comparison_binding_evidence_source", "") or ""
        ),
        "validation_binding_evidence_source": validation_binding_evidence_source,
        "failures": failures,
    }


def _apply_shared_artifact_coherence(
    comparison_targets: list[ComparisonBuildTarget],
    live_results: Mapping[str, Any],
    reports: dict[str, dict[str, Any]],
) -> None:
    """Reject one executable artifact silently standing in for many targets."""
    groups: dict[str, list[ComparisonBuildTarget]] = {}
    for target in comparison_targets:
        report = reports.get(target.target_id)
        if report is None or report["status"] not in {
            *_BOUND_ARTIFACT_STATUSES,
            "pending_variant_execution",
        }:
            continue
        groups.setdefault(str(report["artifact_identity"]), []).append(target)

    for grouped_targets in groups.values():
        if len(grouped_targets) <= 1:
            continue

        equivalence_groups = {
            target.contract.equivalence_group
            for target in grouped_targets
            if target.contract.equivalence_group
        }
        execution_identities = {
            json.dumps(
                _comparison_contract_execution_identity(target.contract),
                sort_keys=True,
                default=str,
            )
            for target in grouped_targets
        }
        if len(equivalence_groups) == 1 and len(execution_identities) == 1 and all(
            target.contract.equivalence_group for target in grouped_targets
        ):
            for target in grouped_targets:
                reports[target.target_id]["status"] = "bound_explicit_equivalence"
            continue

        declarations: dict[str, dict[str, Any]] = {}
        declarations_valid = True
        for target in grouped_targets:
            result = live_results[target.target_id]
            declaration = _declared_class_target_binding(
                result.payoff_cls,
                target.contract,
            )
            if declaration is None or not target.contract.spec_overrides:
                declarations_valid = False
                break
            declarations[target.target_id] = declaration

        if declarations_valid:
            for target in grouped_targets:
                report = reports[target.target_id]
                report["status"] = "pending_shared_variant"
                report["binding_declaration"] = declarations[target.target_id]
            continue

        target_ids = [target.target_id for target in grouped_targets]
        for target in grouped_targets:
            report = reports[target.target_id]
            report["status"] = "unbound_shared_artifact"
            report["failures"].append(
                {
                    "code": "shared_artifact_without_exercised_target_binding",
                    "field": "artifact_identity",
                    "expected": target.target_id,
                    "actual": target_ids,
                }
            )


def _call_comparison_payoff_factory(
    payoff_factory: Callable[..., Any],
    payoff_cls: type,
    spec_schema: object,
    settle: date,
    contract: ComparisonTargetContract,
) -> Any:
    """Call legacy three-argument or target-aware four-argument factories."""
    try:
        signature = inspect.signature(payoff_factory)
    except (TypeError, ValueError):
        signature = None
    if signature is None:
        try:
            return payoff_factory(payoff_cls, spec_schema, settle, contract)
        except TypeError as exc:
            traceback = exc.__traceback__
            message = str(exc).lower()
            arity_error = (
                traceback is not None
                and traceback.tb_next is None
                and "argument" in message
                and any(token in message for token in ("given", "takes", "expected"))
            )
            if not arity_error:
                raise
            return payoff_factory(payoff_cls, spec_schema, settle)
    if any(
        parameter.kind == inspect.Parameter.VAR_POSITIONAL
        for parameter in signature.parameters.values()
    ):
        return payoff_factory(payoff_cls, spec_schema, settle, contract)
    positional = [
        parameter
        for parameter in signature.parameters.values()
        if parameter.kind
        in {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
    ]
    if len(positional) >= 4:
        return payoff_factory(payoff_cls, spec_schema, settle, contract)
    return payoff_factory(payoff_cls, spec_schema, settle)


def _payoff_exercises_spec_overrides(
    payoff: Any,
    contract: ComparisonTargetContract,
) -> tuple[bool, dict[str, Any]]:
    """Verify that target-specific spec overrides reached the executable payoff."""
    expected = dict(contract.spec_overrides)
    if not expected:
        return False, {}
    spec = getattr(payoff, "spec", None)
    if spec is None:
        spec = getattr(payoff, "_spec", None)
    actual: dict[str, Any] = {}
    for name, expected_value in expected.items():
        if isinstance(spec, Mapping):
            actual_value = spec.get(name)
        else:
            actual_value = getattr(spec, name, None)
        actual[name] = actual_value
        if actual_value != expected_value:
            return False, actual
    return True, actual


def _cross_validate_comparison_task(
    comparison_targets: list[ComparisonBuildTarget],
    live_results: dict[str, Any],
    market_state,
    *,
    configured_targets: dict[str, Any],
    payoff_factory: Callable[..., Any] | None = None,
    price_fn: Callable[[Any, Any], float] | None = None,
) -> dict[str, Any]:
    """Instantiate and compare prices across successful comparison builds."""
    from trellis.agent.assembly_tools import resolve_comparison_tolerances
    from trellis.engine.payoff_pricer import price_payoff

    tolerance_pct, target_tolerances_pct = resolve_comparison_tolerances(
        configured_targets,
        target_ids={target.target_id for target in comparison_targets},
        reference_target=next(
            (target.target_id for target in comparison_targets if target.is_reference),
            None,
        ),
    )
    custom_payoff_factory = payoff_factory is not None
    if payoff_factory is None:
        payoff_factory = lambda payoff_cls, spec_schema, settle: _make_test_payoff(
            payoff_cls,
            spec_schema,
            settle,
            market_state=market_state,
        )
    price_fn = price_fn or price_payoff
    settle = getattr(market_state, "settlement", DEFAULT_SETTLEMENT)

    priced: dict[str, float] = {}
    outputs: dict[str, dict[str, float]] = {}
    output_errors: dict[str, str] = {}
    output_metadata: dict[str, dict[str, Any]] = {}
    analytics_contract = configured_targets.get("analytics_contract")
    output_tolerances = {
        str(name): float(tolerance)
        for name, tolerance in dict(
            configured_targets.get("output_tolerances_pct") or {}
        ).items()
    }
    price_errors: dict[str, str] = {}
    artifact_coherence: dict[str, dict[str, Any]] = {}
    for target in comparison_targets:
        result = live_results.get(target.target_id)
        if result is None or not result.success or result.payoff_cls is None:
            continue

        artifact_coherence[target.target_id] = _comparison_target_binding_report(
            target,
            result,
        )

    _apply_shared_artifact_coherence(
        comparison_targets,
        live_results,
        artifact_coherence,
    )

    payoffs: dict[str, Any] = {}
    for target in comparison_targets:
        result = live_results.get(target.target_id)
        report = artifact_coherence.get(target.target_id)
        if (
            result is None
            or report is None
            or report["status"]
            not in {
                *_BOUND_ARTIFACT_STATUSES,
                "pending_shared_variant",
                "pending_variant_execution",
            }
        ):
            continue

        try:
            spec_schema = None
            if not custom_payoff_factory:
                spec_schema = _infer_cached_spec_schema(result.payoff_cls, target.target_id)
                if spec_schema is None:
                    spec_schema = _infer_spec_schema_from_module(
                        import_module(result.payoff_cls.__module__),
                        result.payoff_cls,
                    )
                if spec_schema is None:
                    raise ValueError("Could not infer spec schema for comparison build")
            payoff = _call_comparison_payoff_factory(
                payoff_factory,
                result.payoff_cls,
                spec_schema,
                settle,
                target.contract,
            )
            if target.contract.spec_overrides:
                exercised, actual_overrides = _payoff_exercises_spec_overrides(
                    payoff,
                    target.contract,
                )
                report["exercised_spec_overrides"] = actual_overrides
                if exercised:
                    if report["status"] == "pending_shared_variant":
                        report["status"] = "bound_shared_variant"
                    elif report["status"] == "pending_variant_execution":
                        report["status"] = "bound_unique_artifact"
                else:
                    report["status"] = (
                        "unbound_shared_artifact"
                        if report["status"] == "pending_shared_variant"
                        else "unbound_artifact"
                    )
                    report["failures"].append(
                        {
                            "code": "target_spec_overrides_not_exercised",
                            "field": "spec_overrides",
                            "expected": dict(target.contract.spec_overrides),
                            "actual": actual_overrides,
                        }
                    )
            payoffs[target.target_id] = payoff
        except Exception as exc:
            price_errors[target.target_id] = str(exc)

    coherence_failed = any(
        report.get("status") not in _BOUND_ARTIFACT_STATUSES
        for report in artifact_coherence.values()
    )
    if not coherence_failed and not price_errors:
        for target in comparison_targets:
            payoff = payoffs.get(target.target_id)
            if payoff is None:
                continue
            try:
                target_outputs: dict[str, float] = {}
                if output_tolerances and analytics_contract is None:
                    benchmark_outputs_fn = getattr(payoff, "benchmark_outputs", None)
                    if callable(benchmark_outputs_fn):
                        try:
                            native_payload = benchmark_outputs_fn(market_state)
                            if isinstance(native_payload, Mapping):
                                target_outputs = {
                                    str(name): float(value)
                                    for name, value in dict(native_payload).items()
                                    if isinstance(value, (int, float))
                                }
                        except Exception as exc:
                            output_errors[target.target_id] = str(exc)
                if analytics_contract is not None:
                    from trellis.agent.task_analytics import (
                        evaluate_comparison_analytics,
                        validated_callable_anchor_price,
                        validated_comparison_analytics_values,
                    )

                    anchor = price_fn(payoff, market_state)
                    target_outputs["price"] = validated_callable_anchor_price(anchor)
                    output_metadata[target.target_id] = {"price": dict(anchor.metadata)}
                    try:
                        analytics_payload = evaluate_comparison_analytics(
                            payoff, market_state, target_id=target.target_id,
                            contract=analytics_contract,
                            anchor_price=anchor,
                        )
                        values, metadata = validated_comparison_analytics_values(
                            analytics_payload, target_id=target.target_id,
                            contract=analytics_contract,
                            anchor_price=anchor,
                        )
                        target_outputs.update(values)
                        output_metadata[target.target_id].update(metadata)
                    except Exception as exc:
                        output_errors[target.target_id] = str(exc)
                elif "price" not in target_outputs:
                    target_outputs["price"] = float(price_fn(payoff, market_state))
                priced[target.target_id] = float(target_outputs["price"])
                outputs[target.target_id] = target_outputs
            except Exception as exc:
                price_errors[target.target_id] = str(exc)

    declared_reference_target = next(
        (target.target_id for target in comparison_targets if target.is_reference),
        None,
    )
    reference_target = next(
        (target.target_id for target in comparison_targets if target.is_reference and target.target_id in priced),
        None,
    )
    reference_price = priced.get(reference_target) if reference_target is not None else None

    comparable_targets = [
        target.target_id
        for target in comparison_targets
        if not target.is_reference and target.target_id in priced
    ]
    comparison_relations = _normalized_comparison_relations_for_task(
        comparison_targets,
        configured_targets,
    )
    requires_explicit_reference = any(
        relation in {"<=", ">="}
        for relation in comparison_relations.values()
    )
    if (
        reference_target is None
        and declared_reference_target is None
        and len(comparable_targets) >= 2
        and not requires_explicit_reference
    ):
        reference_price = median(priced[target_id] for target_id in comparable_targets)
        reference_target = "median_internal"

    deviations: dict[str, float] = {}
    passed_targets: list[str] = []
    failed_targets: list[str] = []

    if reference_price is not None:
        denominator = max(abs(reference_price), 1e-12)
        for target_id in comparable_targets:
            target_tolerance_pct = target_tolerances_pct.get(
                target_id,
                tolerance_pct,
            )
            tolerance_amount = denominator * target_tolerance_pct / 100.0
            relation = comparison_relations.get(target_id, "within_tolerance")
            delta = priced[target_id] - reference_price
            deviation_pct = abs(delta) / denominator * 100.0
            deviations[target_id] = round(deviation_pct, 4)
            if relation == "<=":
                passed = priced[target_id] <= reference_price + tolerance_amount
            elif relation == ">=":
                passed = priced[target_id] >= reference_price - tolerance_amount
            else:
                passed = abs(delta) <= tolerance_amount
            if passed:
                passed_targets.append(target_id)
            else:
                failed_targets.append(target_id)

    output_validation: dict[str, dict[str, Any]] = {}
    for output_name, output_tolerance_pct in output_tolerances.items():
        values = {
            target_id: target_outputs[output_name]
            for target_id, target_outputs in outputs.items()
            if output_name in target_outputs
        }
        missing_targets = [
            target_id for target_id in priced if target_id not in values
        ]
        if reference_target in values:
            output_reference_target = reference_target
            output_reference_value = values[reference_target]
            output_comparable_targets = [
                target_id
                for target_id in comparable_targets
                if target_id in values
            ]
        elif len(values) >= 2 and declared_reference_target is None:
            output_reference_target = "median_internal"
            output_reference_value = median(values.values())
            output_comparable_targets = list(values)
        else:
            output_reference_target = reference_target or declared_reference_target
            output_reference_value = None
            output_comparable_targets = []

        output_deviations: dict[str, float] = {}
        output_passed_targets: list[str] = []
        output_failed_targets: list[str] = []
        if output_reference_value is not None:
            denominator = max(abs(output_reference_value), 1e-12)
            tolerance_amount = denominator * output_tolerance_pct / 100.0
            for target_id in output_comparable_targets:
                deviation_pct = (
                    abs(values[target_id] - output_reference_value)
                    / denominator
                    * 100.0
                )
                output_deviations[target_id] = (
                    deviation_pct if analytics_contract is not None
                    else round(deviation_pct, 4)
                )
                if abs(values[target_id] - output_reference_value) <= tolerance_amount:
                    output_passed_targets.append(target_id)
                else:
                    output_failed_targets.append(target_id)

        if missing_targets or output_reference_value is None:
            output_status = "insufficient_results"
        elif output_failed_targets:
            output_status = "failed"
        else:
            output_status = "passed"
        output_validation[output_name] = {
            "status": output_status,
            "tolerance_pct": output_tolerance_pct,
            "values": values,
            "reference_target": output_reference_target,
            "reference_value": output_reference_value,
            "deviations_pct": output_deviations,
            "passed_targets": output_passed_targets,
            "failed_targets": output_failed_targets,
            "missing_targets": missing_targets,
        }
        if analytics_contract is not None:
            output_validation[output_name].update({
                "output_unit": analytics_contract["output_unit"],
                "tolerance_unit": analytics_contract["tolerance_unit"],
            })

    output_validation_failed = any(
        report["status"] != "passed" for report in output_validation.values()
    )

    resolved_reference_target = reference_target or declared_reference_target
    target_acceptance: dict[str, dict[str, Any]] = {}
    for target in comparison_targets:
        target_id = target.target_id
        output_acceptance: dict[str, dict[str, Any]] = {}
        for output_name, report in output_validation.items():
            if (
                report["status"] == "insufficient_results"
                and target_id in priced
            ):
                output_status = "insufficient_results"
            elif target_id in report["missing_targets"]:
                output_status = "insufficient_results"
            elif target_id in report["failed_targets"]:
                output_status = "failed"
            elif target_id in report["passed_targets"]:
                output_status = "passed"
            elif (
                target_id == report["reference_target"]
                and target_id in report["values"]
            ):
                output_status = "reference"
            else:
                output_status = "not_evaluated"
            output_acceptance[output_name] = {
                "status": output_status,
                "reference_target": report["reference_target"],
                "tolerance_pct": report["tolerance_pct"],
                "value": report["values"].get(target_id),
                "deviation_pct": report["deviations_pct"].get(target_id),
            }
            if analytics_contract is not None:
                output_acceptance[output_name].update({
                    "output_unit": report["output_unit"],
                    "tolerance_unit": report["tolerance_unit"],
                    "metadata": output_metadata.get(target_id, {}).get(output_name),
                })
        output_statuses = {
            report["status"] for report in output_acceptance.values()
        }
        if target.is_reference:
            target_status = (
                "insufficient_results"
                if "insufficient_results" in output_statuses
                else "reference"
                if target_id in priced
                else "not_evaluated"
            )
            relation = "reference"
            role = "reference"
        else:
            target_status = (
                "failed"
                if "failed" in output_statuses
                else "insufficient_results"
                if "insufficient_results" in output_statuses
                else "passed"
                if target_id in passed_targets
                else "failed"
                if target_id in failed_targets
                else "insufficient_results"
                if target_id in priced
                else "not_evaluated"
            )
            relation = comparison_relations.get(target_id, "within_tolerance")
            role = "comparison"
        acceptance = {
            "role": role,
            "relation": relation,
            "reference_target": resolved_reference_target,
            "tolerance_pct": target_tolerances_pct.get(target_id, tolerance_pct),
            "tolerance_unit": configured_targets.get("tolerance_unit"),
            "output_unit": configured_targets.get("output_unit"),
            "status": target_status,
        }
        output_currency = configured_targets.get("output_currency")
        if output_currency is not None:
            acceptance["output_currency"] = output_currency
        if output_acceptance:
            acceptance["output_acceptance"] = output_acceptance
        target_acceptance[target_id] = acceptance

    if coherence_failed:
        status = "semantic_artifact_mismatch"
    elif reference_price is None and (
        declared_reference_target is not None
        or len(priced) < 2
        or requires_explicit_reference
    ):
        status = "insufficient_results"
    elif price_errors:
        status = "pricing_error"
    elif failed_targets or output_validation_failed:
        status = "failed"
    else:
        status = "passed"

    return {
        "status": status,
        "configured_targets": configured_targets,
        "prices": priced,
        "outputs": outputs,
        "output_errors": output_errors,
        "output_metadata": output_metadata,
        "output_validation": output_validation,
        "price_errors": price_errors,
        "artifact_coherence": artifact_coherence,
        "artifact_coherence_failures": {
            target_id: list(report.get("failures") or [])
            for target_id, report in artifact_coherence.items()
            if report.get("status") not in _BOUND_ARTIFACT_STATUSES
        },
        "reference_target": resolved_reference_target,
        "reference_price": round(reference_price, 10) if reference_price is not None else None,
        "tolerance_pct": tolerance_pct,
        "target_tolerances_pct": target_tolerances_pct,
        "target_acceptance": target_acceptance,
        "deviations_pct": deviations,
        "comparison_relations": comparison_relations,
        "passed_targets": passed_targets,
        "failed_targets": failed_targets,
        "successful_targets": [target_id for target_id in [target.target_id for target in comparison_targets] if target_id in priced],
    }


def _check_compiled_for_ambiguity(compiled: object | None, task: dict) -> None:
    """Log a WARNING if semantic analysis flagged this description as ambiguous.

    Does not raise — the cached payoff is still valid.  The task description
    should be clarified so future builds produce the correct instrument.
    """
    if compiled is None:
        return
    try:
        request = getattr(compiled, "request", None)
        metadata = getattr(request, "metadata", {}) or {}
        gap = metadata.get("semantic_gap") or {}
        if gap.get("requires_clarification"):
            summary = gap.get("summary", "ambiguous instrument type")
            _log.warning(
                "Task %s (%s) has an ambiguous description: %s. "
                "The cached payoff will be used, but the task description should be clarified.",
                task.get("id"),
                task.get("title"),
                summary,
            )
    except Exception as exc:
        _log.debug("_check_compiled_for_ambiguity: could not read metadata: %s", exc)


def prepare_existing_task(task: dict, *, model: str = "gpt-5.4-mini") -> PreparedTask:
    """Resolve a task to an existing generated payoff class without rebuilding."""
    description = task_to_description(task)
    instrument_type = task_to_instrument_type(task)
    preferred_method = benchmark_preferred_method(task)

    if instrument_type is None:
        generic_plan = plan_build(description, set(), model=model)
        generic_payoff_cls = _try_import_existing(generic_plan)
        if generic_payoff_cls is None:
            generic_payoff_cls = _load_payoff_class_from_plan(generic_plan)
        generic_schema = None
        if generic_payoff_cls is not None:
            generic_schema = _infer_cached_spec_schema(
                generic_payoff_cls,
                task["title"],
                instrument_type=instrument_type,
            )

        if generic_payoff_cls is None or generic_schema is None:
            generic_payoff_cls, generic_schema = _load_generic_fallback_cached_agent(task["title"])

        if generic_payoff_cls is None or generic_schema is None:
            raise ValueError(
                f"Offline benchmark requires a deterministic instrument type for {task['id']}"
            )

        return PreparedTask(
            task_id=task["id"],
            title=task["title"],
            description=description,
            instrument_type="generic",
            requirements=set(),
            payoff_cls=generic_payoff_cls,
            spec_schema=generic_schema,
            compiled_request=None,
        )

    # Use compile_build_request for all instrument types so semantic
    # analysis (concept resolution, gap classification, ambiguity
    # detection) runs on the batch path — not just the NLP path.
    # Falls back to select_pricing_method only on expected registry/plan
    # misses; unexpected errors (RuntimeError, ImportError, …) propagate.
    try:
        try:
            compiled = compile_build_request(
                description,
                instrument_type=instrument_type,
                model=model,
                preferred_method=preferred_method,
            )
        except TypeError as exc:
            if "preferred_method" not in str(exc):
                raise
            compiled = compile_build_request(
                description,
                instrument_type=instrument_type,
                model=model,
            )
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        _log.warning(
            "compile_build_request degraded for task %s (%s): %s — "
            "falling back to select_pricing_method",
            task.get("id"),
            instrument_type,
            exc,
        )
        compiled = None

    if compiled is not None:
        pricing_plan = compiled.pricing_plan  # AttributeError here is a bug — propagate
        _check_compiled_for_ambiguity(compiled, task)
    else:
        pricing_plan = select_pricing_method(
            description,
            instrument_type=instrument_type,
            model=model,
        )
    if pricing_plan is None:
        raise ValueError(
            f"Could not determine a pricing plan for {task['id']} ({instrument_type})"
        )
    request_metadata = (
        getattr(getattr(compiled, "request", None), "metadata", {}) or {}
        if compiled is not None
        else {}
    )
    runtime_contract = dict(request_metadata.get("runtime_contract") or {})
    authoritative_instrument_type = resolve_authoritative_instrument_type(
        instrument_type,
        request_metadata.get("instrument_type"),
        runtime_contract.get("instrument_type"),
        getattr(getattr(compiled, "product_ir", None), "instrument", None) if compiled is not None else None,
        getattr(getattr(compiled, "semantic_blueprint", None), "semantic_id", None)
        if compiled is not None
        else None,
    ) or instrument_type
    preferred_method = getattr(pricing_plan, "method", None)
    try:
        plan = plan_build(
            description,
            pricing_plan.required_market_data,
            model=model,
            instrument_type=authoritative_instrument_type,
            preferred_method=preferred_method,
        )
    except TypeError as exc:
        if "preferred_method" not in str(exc):
            raise
        plan = plan_build(
            description,
            pricing_plan.required_market_data,
            model=model,
            instrument_type=authoritative_instrument_type,
        )
    payoff_cls = _try_import_existing(plan)
    spec_schema = plan.spec_schema

    if payoff_cls is not None and spec_schema is None:
        inferred_schema = _infer_cached_spec_schema(
            payoff_cls,
            task["title"],
            instrument_type=authoritative_instrument_type,
        )
        if inferred_schema is not None:
            spec_schema = inferred_schema

    if payoff_cls is None or spec_schema is None:
        payoff_cls, spec_schema = _load_fallback_cached_agent(
            authoritative_instrument_type,
            task["title"],
        )

    if payoff_cls is None or spec_schema is None:
        raise FileNotFoundError(
            f"No cached agent module found for {task['id']} ({authoritative_instrument_type})"
        )
    spec_schema = _resolve_runtime_spec_schema(payoff_cls, spec_schema)

    return PreparedTask(
        task_id=task["id"],
        title=task["title"],
        description=description,
        instrument_type=authoritative_instrument_type,
        requirements=set(pricing_plan.required_market_data),
        payoff_cls=payoff_cls,
        spec_schema=spec_schema,
        compiled_request=compiled,
    )


def _capture_task_pricing_snapshot(
    *,
    payoff_cls: type | None,
    spec_schema: object | None,
    market_state,
    spec_overrides: Mapping[str, Any] | None = None,
    price_fn: Callable[[Any, Any], float] | None = None,
) -> dict[str, Any]:
    """Price one successful task result under the actual runtime schema."""
    from trellis.engine.payoff_pricer import price_payoff

    if payoff_cls is None:
        return {}
    runtime_spec_schema = _resolve_runtime_spec_schema(payoff_cls, spec_schema)
    if runtime_spec_schema is None:
        return {}

    settle = getattr(market_state, "settlement", DEFAULT_SETTLEMENT)
    payoff = _make_test_payoff(
        payoff_cls,
        runtime_spec_schema,
        settle,
        market_state=market_state,
        spec_overrides=spec_overrides,
    )
    evaluator = price_fn or price_payoff
    extra_outputs: dict[str, Any] = {}
    benchmark_outputs_fn = getattr(payoff, "benchmark_outputs", None)
    if callable(benchmark_outputs_fn):
        payload = benchmark_outputs_fn(market_state)
        if isinstance(payload, Mapping):
            extra_outputs = {
                str(key): float(value)
                for key, value in dict(payload).items()
                if isinstance(value, (int, float))
            }
    if not extra_outputs:
        return {"price": float(evaluator(payoff, market_state))}
    if "price" not in extra_outputs:
        extra_outputs["price"] = float(evaluator(payoff, market_state))
    return {
        "price": float(extra_outputs["price"]),
        "benchmark_outputs": extra_outputs,
    }


def _apply_benchmark_greek_fallback(
    result: dict[str, Any],
    *,
    payoff: Any,
    market_state: Any,
    binding: Mapping[str, Any] | None,
    native_outputs: Mapping[str, Any] | None,
) -> None:
    """Populate bump-and-reprice Greek fields on *result* when declared.

    If ``binding`` carries a ``greek_fallback`` policy, invoke
    :func:`compute_bump_and_reprice_greeks` and merge the resulting Greeks,
    skipped reasons, and policy name onto ``result``.  A no-op when no
    binding is supplied or the policy is absent/unrecognized so callers
    outside the FinancePy parity benchmark remain unchanged (QUA-863).
    """
    if not isinstance(binding, Mapping):
        return
    report = compute_bump_and_reprice_greeks(
        payoff,
        market_state,
        binding=binding,
        already_emitted=native_outputs or {},
    )
    if report.policy and report.policy != "none":
        result["benchmark_greek_policy"] = report.policy
    if report.greeks:
        result["benchmark_greeks"] = dict(report.greeks)
    if report.skipped:
        result["benchmark_greek_skipped"] = dict(report.skipped)


def benchmark_existing_task(
    task: dict,
    *,
    market_state,
    repeats: int = 5,
    warmups: int = 1,
    model: str = "gpt-5.4-mini",
    timer: Callable[[], float] = perf_counter,
    price_fn: Callable[[Any, Any], float] | None = None,
    spec_overrides: Mapping[str, Any] | None = None,
    binding: Mapping[str, Any] | None = None,
    native_outputs: Mapping[str, Any] | None = None,
) -> dict:
    """Benchmark pricing runtime for an existing generated payoff class.

    When ``binding`` is supplied and declares a
    ``greek_fallback: bump_and_reprice`` policy, any declared Greek the
    payoff did not emit natively (per ``native_outputs``) is computed via
    the measures in :mod:`trellis.analytics.measures` and returned under
    ``benchmark_greeks`` / ``benchmark_greek_skipped``.  (QUA-863.)
    """
    from trellis.engine.payoff_pricer import price_payoff

    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    if warmups < 0:
        raise ValueError("warmups must be >= 0")

    price_fn = price_fn or price_payoff
    prepared = prepare_existing_task(task, model=model)
    settle = getattr(market_state, "settlement", DEFAULT_SETTLEMENT)
    runtime_spec_schema = _resolve_runtime_spec_schema(
        prepared.payoff_cls,
        prepared.spec_schema,
    )

    t0 = timer()
    payoff = _make_test_payoff(
        prepared.payoff_cls,
        runtime_spec_schema,
        settle,
        market_state=market_state,
        spec_overrides=spec_overrides,
    )
    instantiate_seconds = timer() - t0

    for _ in range(warmups):
        price_fn(payoff, market_state)

    durations: list[float] = []
    last_price: float | None = None
    for _ in range(repeats):
        start = timer()
        last_price = price_fn(payoff, market_state)
        durations.append(timer() - start)

    result = {
        "task_id": prepared.task_id,
        "title": prepared.title,
        "instrument_type": prepared.instrument_type,
        "payoff_class": prepared.payoff_cls.__name__,
        "warmups": warmups,
        "repeats": repeats,
        "instantiate_seconds": round(instantiate_seconds, 6),
        "mean_seconds": round(mean(durations), 6),
        "min_seconds": round(min(durations), 6),
        "max_seconds": round(max(durations), 6),
        "last_price": last_price,
    }
    _apply_benchmark_greek_fallback(
        result,
        payoff=payoff,
        market_state=market_state,
        binding=binding,
        native_outputs=native_outputs,
    )
    return result


def benchmark_generated_artifact(
    task: dict,
    *,
    generated_artifact: Mapping[str, Any],
    market_state,
    repeats: int = 5,
    warmups: int = 1,
    timer: Callable[[], float] = perf_counter,
    price_fn: Callable[[Any, Any], float] | None = None,
    spec_overrides: Mapping[str, Any] | None = None,
    binding: Mapping[str, Any] | None = None,
    native_outputs: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Benchmark an already-built generated artifact without falling back to cached adapters.

    Accepts the same ``binding`` / ``native_outputs`` kwargs as
    :func:`benchmark_existing_task` so the FinancePy parity harness can feed
    the bump-and-reprice Greek fallback (QUA-863) into fresh-generated
    artifacts as well.
    """
    from trellis.engine.payoff_pricer import price_payoff

    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    if warmups < 0:
        raise ValueError("warmups must be >= 0")

    price_fn = price_fn or price_payoff
    payoff_cls, runtime_spec_schema = _load_generated_artifact_payoff(generated_artifact)
    settle = getattr(market_state, "settlement", DEFAULT_SETTLEMENT)

    t0 = timer()
    payoff = _make_test_payoff(
        payoff_cls,
        runtime_spec_schema,
        settle,
        market_state=market_state,
        spec_overrides=spec_overrides,
    )
    instantiate_seconds = timer() - t0

    for _ in range(warmups):
        price_fn(payoff, market_state)

    durations: list[float] = []
    last_price: float | None = None
    for _ in range(repeats):
        start = timer()
        last_price = price_fn(payoff, market_state)
        durations.append(timer() - start)

    result: dict[str, Any] = {
        "task_id": str(task.get("id") or ""),
        "title": str(task.get("title") or ""),
        "instrument_type": canonical_benchmark_instrument_type(task) or str(task.get("instrument_type") or ""),
        "payoff_class": payoff_cls.__name__,
        "warmups": warmups,
        "repeats": repeats,
        "instantiate_seconds": round(instantiate_seconds, 6),
        "mean_seconds": round(mean(durations), 6),
        "min_seconds": round(min(durations), 6),
        "max_seconds": round(max(durations), 6),
        "last_price": last_price,
        "execution_module_name": str(generated_artifact.get("module_name") or ""),
        "execution_module_path": str(generated_artifact.get("module_path") or ""),
        "execution_file_path": str(generated_artifact.get("file_path") or ""),
        "execution_code_hash": str(generated_artifact.get("code_hash") or ""),
        "execution_is_fresh_build": bool(generated_artifact.get("is_fresh_build")),
    }
    _apply_benchmark_greek_fallback(
        result,
        payoff=payoff,
        market_state=market_state,
        binding=binding,
        native_outputs=native_outputs,
    )
    return result


def _load_fallback_cached_agent(
    instrument_type: str,
    task_title: str,
) -> tuple[type | None, SpecSchema | None]:
    """Load an explicitly mapped cached agent payoff when planner metadata is too weak."""
    fallback = _FALLBACK_AGENT_MODULES.get(instrument_type)
    if fallback is None:
        return None, None

    module_name, payoff_class_name = fallback
    try:
        module = import_module(module_name)
    except Exception:
        return None, None

    payoff_cls = getattr(module, payoff_class_name, None)
    if payoff_cls is None:
        return None, None

    return payoff_cls, _infer_spec_schema_from_module(module, payoff_cls)


def _load_generic_fallback_cached_agent(task_title: str) -> tuple[type | None, SpecSchema | None]:
    """Load a checked-in cached generic payoff for known benchmark tasks."""
    title_lower = task_title.lower()
    for tokens, module_name, payoff_class_name in _GENERIC_FALLBACK_AGENT_MODULES:
        if not all(token in title_lower for token in tokens):
            continue
        try:
            module = import_module(module_name)
        except Exception:
            return None, None
        payoff_cls = getattr(module, payoff_class_name, None)
        if payoff_cls is None:
            return None, None
        return payoff_cls, _infer_spec_schema_from_module(module, payoff_cls)
    return None, None


def _load_payoff_class_from_plan(plan) -> type | None:
    """Import a cached agent module directly from the planner path and find its payoff class."""
    step = plan.steps[0] if getattr(plan, "steps", None) else None
    if step is None:
        return None

    module_path = getattr(step, "module_path", "")
    if not module_path:
        return None

    module_name = f"trellis.{module_path.replace('/', '.').replace('.py', '')}"
    try:
        module = import_module(module_name)
    except Exception:
        return None

    return _find_cached_payoff_class(module)


def _infer_cached_spec_schema(
    payoff_cls: type,
    task_title: str,
    *,
    instrument_type: str | None = None,
) -> SpecSchema | None:
    """Infer a spec schema from a cached generic module if it matches the task."""
    from trellis.agent.planner import STATIC_SPECS

    try:
        module = import_module(payoff_cls.__module__)
    except Exception:
        return None

    if not _module_matches_task(module, task_title):
        return None

    inferred = _infer_spec_schema_from_module(module, payoff_cls)
    if inferred is None:
        return None

    normalized_instrument = normalize_instrument_type(instrument_type)
    expected = STATIC_SPECS.get(normalized_instrument)
    if expected is not None and inferred.spec_name != expected.spec_name:
        return None

    return inferred


def _module_matches_task(module, task_title: str) -> bool:
    """Check whether a cached generic module appears to correspond to the task."""
    doc = (getattr(module, "__doc__", "") or "").lower()
    title = task_title.lower()
    if title in doc:
        return True

    tokens = [
        token.strip("():,-")
        for token in title.split()
        if token.strip("():,-") and token.strip("():,-") not in _GENERIC_TITLE_STOPWORDS
    ]
    shared = sum(1 for token in tokens if token in doc)
    return shared >= min(3, len(tokens)) if tokens else False


def _infer_spec_schema_from_module(module, payoff_cls: type) -> SpecSchema | None:
    """Infer a planner-compatible spec schema from a cached module dataclass."""
    spec_cls = _infer_spec_cls_from_payoff_signature(payoff_cls)
    for value in module.__dict__.values():
        if spec_cls is not None:
            break
        if isinstance(value, type) and is_dataclass(value) and value.__name__.endswith("Spec"):
            spec_cls = value
            break

    if spec_cls is None:
        return None

    field_defs = []
    for field in fields(spec_cls):
        field_defs.append(
            FieldDef(
                name=field.name,
                type=_annotation_to_field_type(field.type),
                description="",
                default=None if field.default is MISSING and field.default_factory is MISSING else repr(
                    field.default if field.default is not MISSING else None
                ),
            )
        )

    return SpecSchema(
        class_name=payoff_cls.__name__,
        spec_name=spec_cls.__name__,
        requirements=[],
        fields=field_defs,
    )


def _infer_spec_cls_from_payoff_signature(payoff_cls: type) -> type | None:
    """Infer a spec dataclass from a payoff constructor annotation."""
    try:
        signature = inspect.signature(payoff_cls.__init__)
    except (TypeError, ValueError):
        return None
    for parameter in signature.parameters.values():
        if parameter.name == "self":
            continue
        annotation = parameter.annotation
        if isinstance(annotation, str):
            annotation = getattr(
                sys.modules.get(getattr(payoff_cls, "__module__", "")),
                annotation,
                None,
            )
        if (
            isinstance(annotation, type)
            and is_dataclass(annotation)
            and annotation.__name__.endswith("Spec")
        ):
            return annotation
    return None


def _find_cached_payoff_class(module) -> type | None:
    """Find the first non-dataclass payoff-like class in a cached module."""
    for value in module.__dict__.values():
        if not isinstance(value, type):
            continue
        if is_dataclass(value):
            continue
        if callable(getattr(value, "evaluate", None)):
            return value
    return None


def _annotation_to_field_type(annotation) -> str:
    """Map Python/dataclass annotations to planner field type strings."""
    if isinstance(annotation, str):
        normalized = annotation.replace(" ", "")
        if normalized == "tuple[date,...]":
            return "tuple[date, ...]"
        if normalized in {"tuple[date,...]|None", "None|tuple[date,...]"}:
            return "tuple[date, ...] | None"
        return annotation if annotation in {
            "float",
            "int",
            "str",
            "bool",
            "date",
            "str | None",
            "float | None",
            "int | None",
            "tuple[date, ...]",
            "tuple[date, ...] | None",
            "Frequency",
            "DayCountConvention",
        } else "str"

    if annotation is float:
        return "float"
    if annotation is int:
        return "int"
    if annotation is str:
        return "str"
    if annotation is bool:
        return "bool"
    if annotation is date:
        return "date"

    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is tuple and args == (date, Ellipsis):
        return "tuple[date, ...]"
    if args and type(None) in args:
        non_none = tuple(arg for arg in args if arg is not type(None))
        if len(non_none) == 1:
            inner = _annotation_to_field_type(non_none[0])
            if inner in {"float", "int", "str", "tuple[date, ...]"}:
                return f"{inner} | None"

    annotation_name = getattr(annotation, "__name__", None)
    if annotation_name in {"Frequency", "DayCountConvention"}:
        return annotation_name

    return "str"
