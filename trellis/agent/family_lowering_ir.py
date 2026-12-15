"""Typed family-level lowering IRs for migrated semantic routes."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import TYPE_CHECKING

from trellis.agent.semantic_tokens import (
    EVENT_TRIGGERED_TWO_LEGGED_CONTRACT_FAMILY,
)
from trellis.core.types import TimelineRole

if TYPE_CHECKING:
    from trellis.agent.backend_bindings import ResolvedBackendBindingSpec

def _tuple_unique(values) -> tuple[str, ...]:
    """Return a deduplicated tuple of non-empty string values."""
    result: list[str] = []
    for value in values or ():
        text = str(value or "").strip()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def _canonical_semantic_family(value: str | None) -> str:
    """Normalize one family alias onto its canonical semantic identifier."""
    return str(value or "").strip().lower()


@dataclass(frozen=True)
class BaseFamilyLoweringIR:
    """Shared typed summary passed from semantic compilation to route lowering."""

    route_id: str
    route_family: str
    product_instrument: str
    payoff_family: str
    required_input_ids: tuple[str, ...] = ()
    market_data_requirements: frozenset[str] = frozenset()
    timeline_roles: frozenset[TimelineRole] = frozenset()
    requested_outputs: tuple[str, ...] = ()
    reporting_currency: str = ""


@dataclass(frozen=True)
class SemanticEventSpec:
    """One semantic event inside the universal event/control program."""

    event_name: str = ""
    event_kind: str = ""
    schedule_role: str = ""
    phase: str = ""
    value_semantics: str = ""
    state_binding: str = ""
    transform_kind: str = ""


@dataclass(frozen=True)
class SemanticEventTimeSpec:
    """One event-time bucket in the universal event program."""

    event_date: str = ""
    schedule_roles: tuple[str, ...] = ()
    phase_sequence: tuple[str, ...] = ()
    events: tuple[SemanticEventSpec, ...] = ()


@dataclass(frozen=True)
class EventProgramIR:
    """Universal semantic event timeline shared across family lowerings."""

    timeline: tuple[SemanticEventTimeSpec, ...] = ()

    @property
    def event_dates(self) -> tuple[str, ...]:
        """Return stable event dates across the semantic event program."""
        dates: list[str] = []
        for bucket in self.timeline:
            event_date = str(bucket.event_date or "").strip()
            if event_date and event_date not in dates:
                dates.append(event_date)
        return tuple(dates)

    @property
    def event_kinds(self) -> tuple[str, ...]:
        """Return stable event kinds across the semantic event program."""
        kinds: list[str] = []
        for bucket in self.timeline:
            for event in bucket.events:
                kind = str(event.event_kind or "").strip()
                if kind and kind not in kinds:
                    kinds.append(kind)
        return tuple(kinds)

    @property
    def transform_kinds(self) -> tuple[str, ...]:
        """Return stable transform kinds across the semantic event program."""
        kinds: list[str] = []
        for bucket in self.timeline:
            for event in bucket.events:
                kind = str(event.transform_kind or "").strip()
                if kind and kind not in kinds:
                    kinds.append(kind)
        return tuple(kinds)


@dataclass(frozen=True)
class ControlProgramIR:
    """Universal semantic control contract shared across family lowerings."""

    control_style: str = "identity"
    controller_role: str = "none"
    decision_phase: str = "decision"
    schedule_role: str = ""
    exercise_style: str = ""


@dataclass(frozen=True)
class AnalyticalBlack76IR(BaseFamilyLoweringIR):
    """Typed lowering payload for vanilla analytical Black76 routes."""

    option_type: str = "call"
    kernel_symbol: str = "black76_call"
    market_mapping: str = "spot_discount_vol_to_forward"


@dataclass(frozen=True)
class TransformStateSpec:
    """Typed state-space contract for one bounded transform-pricing problem."""

    state_variable: str = ""
    dimension: int = 1
    state_tags: tuple[str, ...] = ()
    coordinate_chart: str = "spot"


@dataclass(frozen=True)
class TransformCharacteristicSpec:
    """Typed characteristic-function contract for one transform pricing lane."""

    model_family: str = ""
    characteristic_family: str = ""
    supported_methods: tuple[str, ...] = ("fft", "cos")
    backend_capability: str = "raw_kernel_only"


@dataclass(frozen=True)
class TransformControlSpec:
    """Typed control contract for one bounded transform pricing lane."""

    control_style: str = "identity"
    controller_role: str = "holder"


@dataclass(frozen=True)
class TransformPricingIR(BaseFamilyLoweringIR):
    """Typed lowering payload for bounded transform-pricing routes."""

    state_spec: TransformStateSpec = field(default_factory=TransformStateSpec)
    characteristic_spec: TransformCharacteristicSpec = field(
        default_factory=TransformCharacteristicSpec
    )
    control_program: ControlProgramIR = field(default_factory=ControlProgramIR)
    control_spec: TransformControlSpec = field(default_factory=TransformControlSpec)
    terminal_payoff_kind: str = ""
    strike_semantics: str = ""
    quote_semantics: str = ""
    helper_symbol: str = ""
    market_mapping: str = ""
    compatibility_wrapper: str = ""


@dataclass(frozen=True)
class TerminalBasketPricingIR(BaseFamilyLoweringIR):
    """Typed composition contract for two-asset terminal basket pricing."""

    method_family: str = ""
    resolver_symbol: str = "resolve_terminal_basket_inputs"
    algorithm_symbols: tuple[str, ...] = ()
    payoff_symbol: str = "terminal_basket_option_payoff"
    process_symbol: str = ""
    engine_symbol: str = ""
    characteristic_symbol: str = ""
    market_mapping: str = (
        "terminal_basket_spot_discount_vol_carry_correlation_inputs"
    )
    helper_symbol: str = ""
    compatibility_wrapper: str = ""


@dataclass(frozen=True)
class MCStateSpec:
    """Typed state-space contract for one event-aware Monte Carlo problem."""

    state_variable: str = ""
    dimension: int = 1
    state_tags: tuple[str, ...] = ()
    state_layout: str = "scalar"


@dataclass(frozen=True)
class MCProcessSpec:
    """Typed stochastic-process contract for one Monte Carlo problem."""

    process_family: str = ""
    simulation_scheme: str = ""
    process_tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class MCEventSpec:
    """One typed event replayed against Monte Carlo state."""

    event_name: str = ""
    event_kind: str = ""
    schedule_role: str = ""
    phase: str = ""
    value_semantics: str = ""
    state_binding: str = ""


@dataclass(frozen=True)
class MCEventTimeSpec:
    """One event-time bucket compiled from typed semantic schedules."""

    event_date: str = ""
    schedule_roles: tuple[str, ...] = ()
    phase_sequence: tuple[str, ...] = ()
    events: tuple[MCEventSpec, ...] = ()


@dataclass(frozen=True)
class MCPathRequirementSpec:
    """Typed reduced-state requirement for one Monte Carlo family instance."""

    requirement_kind: str = "terminal_only"
    snapshot_schedule_role: str = ""
    reducer_kinds: tuple[str, ...] = ()
    replay_mode: str = "none"
    stored_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class MCPayoffReducerSpec:
    """Typed payoff-aggregation contract for one Monte Carlo family instance."""

    reducer_kind: str = ""
    reducer_symbol: str = ""
    output_semantics: str = ""
    event_dependencies: tuple[str, ...] = ()


@dataclass(frozen=True)
class MCControlSpec:
    """Typed control semantics for one Monte Carlo family instance."""

    control_style: str = "identity"
    controller_role: str = "none"


@dataclass(frozen=True)
class MCMeasureSpec:
    """Typed measure/numeraire contract for one Monte Carlo problem."""

    measure_family: str = "risk_neutral"
    numeraire_binding: str = "discount_curve"


@dataclass(frozen=True)
class SimulationFactorSpec:
    """One named latent factor inside the broader simulation substrate."""

    factor_name: str = ""
    factor_role: str = ""
    units: str = ""


@dataclass(frozen=True)
class SimulationStateSpec:
    """Typed factor-state contract for the reusable simulation substrate."""

    dimension: int = 1
    state_layout: str = "scalar"
    state_tags: tuple[str, ...] = ()
    coordinate_chart: str = "physical"
    factors: tuple[SimulationFactorSpec, ...] = ()


@dataclass(frozen=True)
class SimulationProcessBundleSpec:
    """Typed process/calibration bundle for one simulation substrate instance."""

    process_family: str = ""
    factor_dimension: int = 1
    simulation_method: str = ""
    calibration_symbol: str = ""
    process_tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class SimulatedMarketProjectionSpec:
    """Typed `Phi_t` contract from factor state onto valuation-facing views."""

    projection_family: str = ""
    output_kind: str = ""
    target_market: str = ""
    state_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class StateTransitionSpec:
    """One observable-driven contract-state transition on the observation grid."""

    transition_kind: str = ""
    observable_id: str = ""
    state_binding: str = ""
    phase: str = ""


@dataclass(frozen=True)
class ObservationProgramSpec:
    """Typed observable / reducer program projected onto factor-state simulation."""

    observable_ids: tuple[str, ...] = ()
    observable_kinds: tuple[str, ...] = ()
    state_transitions: tuple[StateTransitionSpec, ...] = ()
    phase_sequence: tuple[str, ...] = ()
    terminal_value_symbol: str = ""


@dataclass(frozen=True)
class ConditionalValuationSpec:
    """Typed conditional-valuation contract for intermediate-date value maps."""

    valuation_style: str = ""
    model_family: str = ""
    basis_family: str = ""
    supports_exact: bool = False
    requires_train_eval_split: bool = False


@dataclass(frozen=True)
class FactorStateSimulationIR(BaseFamilyLoweringIR):
    """Typed lowering payload for the reusable factor-state simulation substrate."""

    product_instrument: str = "simulation_program"
    payoff_family: str = "conditional_valuation"
    engine_family: str = "simulation"
    state_spec: SimulationStateSpec = field(default_factory=SimulationStateSpec)
    process_spec: SimulationProcessBundleSpec = field(
        default_factory=SimulationProcessBundleSpec
    )
    projection_spec: SimulatedMarketProjectionSpec = field(
        default_factory=SimulatedMarketProjectionSpec
    )
    observation_program: ObservationProgramSpec = field(
        default_factory=ObservationProgramSpec
    )
    conditional_valuation: ConditionalValuationSpec = field(
        default_factory=ConditionalValuationSpec
    )
    event_program: EventProgramIR = field(default_factory=EventProgramIR)
    control_program: ControlProgramIR = field(default_factory=ControlProgramIR)
    measure_spec: MCMeasureSpec = field(default_factory=MCMeasureSpec)
    helper_symbol: str = ""
    market_mapping: str = ""

    @property
    def factor_names(self) -> tuple[str, ...]:
        """Return the stable ordered factor names carried by the state spec."""
        names = [
            factor.factor_name
            for factor in self.state_spec.factors
            if str(factor.factor_name or "").strip()
        ]
        return tuple(names)


@dataclass(frozen=True)
class MCCalibrationBindingSpec:
    """Typed quote/calibration prerequisites for one Monte Carlo route."""

    model_family: str = ""
    quote_family: str = ""
    required_parameters: tuple[str, ...] = ()
    requires_quote_normalization: bool = False


@dataclass(frozen=True)
class EventAwareMonteCarloIR(BaseFamilyLoweringIR):
    """Typed lowering payload for bounded event-aware Monte Carlo routes."""

    state_spec: MCStateSpec = field(default_factory=MCStateSpec)
    process_spec: MCProcessSpec = field(default_factory=MCProcessSpec)
    event_program: EventProgramIR = field(default_factory=EventProgramIR)
    control_program: ControlProgramIR = field(default_factory=ControlProgramIR)
    path_requirement_spec: MCPathRequirementSpec = field(default_factory=MCPathRequirementSpec)
    payoff_reducer_spec: MCPayoffReducerSpec = field(default_factory=MCPayoffReducerSpec)
    control_spec: MCControlSpec = field(default_factory=MCControlSpec)
    measure_spec: MCMeasureSpec = field(default_factory=MCMeasureSpec)
    calibration_binding: MCCalibrationBindingSpec | None = None
    event_timeline: tuple[MCEventTimeSpec, ...] = ()
    event_specs: tuple[MCEventSpec, ...] = ()
    helper_symbol: str = ""
    market_mapping: str = ""
    compatibility_wrapper: str = ""

    @property
    def event_kinds(self) -> tuple[str, ...]:
        """Return the stable event kinds encoded on this Monte Carlo IR."""
        kinds: list[str] = []
        for event in self.event_specs:
            kind = str(event.event_kind or "").strip()
            if kind and kind not in kinds:
                kinds.append(kind)
        for bucket in self.event_timeline:
            for event in bucket.events:
                kind = str(event.event_kind or "").strip()
                if kind and kind not in kinds:
                    kinds.append(kind)
        return tuple(kinds)

    @property
    def event_dates(self) -> tuple[str, ...]:
        """Return the stable event dates carried by the typed event timeline."""
        dates: list[str] = []
        for bucket in self.event_timeline:
            event_date = str(bucket.event_date or "").strip()
            if event_date and event_date not in dates:
                dates.append(event_date)
        return tuple(dates)

    @property
    def reducer_kinds(self) -> tuple[str, ...]:
        """Return the stable reducer kinds required by the Monte Carlo IR."""
        kinds: list[str] = []
        for kind in getattr(self.path_requirement_spec, "reducer_kinds", ()) or ():
            text = str(kind or "").strip()
            if text and text not in kinds:
                kinds.append(text)
        reducer_kind = str(getattr(self.payoff_reducer_spec, "reducer_kind", "") or "").strip()
        if reducer_kind and reducer_kind not in kinds:
            kinds.append(reducer_kind)
        return tuple(kinds)


@dataclass(frozen=True)
class PDEStateSpec:
    """Typed state-space contract for one event-aware PDE problem."""

    state_variable: str = ""
    dimension: int = 1
    state_tags: tuple[str, ...] = ()
    coordinate_chart: str = "physical"


@dataclass(frozen=True)
class PDEOperatorSpec:
    """Typed generator/solver contract for one event-aware PDE problem."""

    operator_family: str = ""
    solver_family: str = "theta_method"
    stepping_scheme: str = ""


@dataclass(frozen=True)
class PDEEventTransformSpec:
    """One typed event transform applied on the rollback timeline."""

    transform_kind: str = ""
    schedule_role: str = ""
    value_semantics: str = ""
    state_mapping_symbol: str = ""


@dataclass(frozen=True)
class PDEEventTimeSpec:
    """One event-time bucket compiled from typed semantic schedules."""

    event_date: str = ""
    schedule_roles: tuple[str, ...] = ()
    phase_sequence: tuple[str, ...] = ()
    transforms: tuple[PDEEventTransformSpec, ...] = ()


@dataclass(frozen=True)
class PDEControlSpec:
    """Typed control/obstacle semantics for one PDE rollback."""

    control_style: str = "identity"
    controller_role: str = "none"


@dataclass(frozen=True)
class PDEBoundarySpec:
    """Typed boundary and terminal-condition contract for one PDE rollback."""

    terminal_condition_kind: str = ""
    lower_boundary_kind: str = "default"
    upper_boundary_kind: str = "default"


@dataclass(frozen=True)
class EventAwarePDEIR(BaseFamilyLoweringIR):
    """Typed lowering payload for bounded event-aware 1D PDE routes."""

    state_spec: PDEStateSpec = field(default_factory=PDEStateSpec)
    operator_spec: PDEOperatorSpec = field(default_factory=PDEOperatorSpec)
    event_program: EventProgramIR = field(default_factory=EventProgramIR)
    control_program: ControlProgramIR = field(default_factory=ControlProgramIR)
    control_spec: PDEControlSpec = field(default_factory=PDEControlSpec)
    boundary_spec: PDEBoundarySpec = field(default_factory=PDEBoundarySpec)
    event_timeline: tuple[PDEEventTimeSpec, ...] = ()
    event_transforms: tuple[PDEEventTransformSpec, ...] = ()
    helper_symbol: str = ""
    market_mapping: str = ""
    compatibility_wrapper: str = ""

    @property
    def event_transform_kinds(self) -> tuple[str, ...]:
        """Return the stable event-transform kinds encoded on this PDE IR."""
        kinds: list[str] = []
        for transform in self.event_transforms:
            kind = str(transform.transform_kind or "").strip()
            if kind and kind not in kinds:
                kinds.append(kind)
        for bucket in self.event_timeline:
            for transform in bucket.transforms:
                kind = str(transform.transform_kind or "").strip()
                if kind and kind not in kinds:
                    kinds.append(kind)
        return tuple(kinds)

    @property
    def event_dates(self) -> tuple[str, ...]:
        """Return the stable event dates carried by the typed event timeline."""
        dates: list[str] = []
        for bucket in self.event_timeline:
            event_date = str(bucket.event_date or "").strip()
            if event_date and event_date not in dates:
                dates.append(event_date)
        return tuple(dates)


@dataclass(frozen=True)
class VanillaEquityPDEIR(EventAwarePDEIR):
    """Transitional compatibility wrapper for vanilla equity theta-method PDE routes.

    End state: once downstream trace/readers and route review surfaces stop
    keying on the legacy family-IR type, the vanilla route should emit a plain
    ``EventAwarePDEIR`` instance directly.
    """

    state_spec: PDEStateSpec = field(
        default_factory=lambda: PDEStateSpec(
            state_variable="spot",
            dimension=1,
            state_tags=("terminal_markov", "recombining_safe"),
            coordinate_chart="spot",
        )
    )
    operator_spec: PDEOperatorSpec = field(
        default_factory=lambda: PDEOperatorSpec(
            operator_family="black_scholes_1d",
            solver_family="theta_method",
            stepping_scheme="theta_0.5",
        )
    )
    control_spec: PDEControlSpec = field(
        default_factory=lambda: PDEControlSpec(
            control_style="identity",
            controller_role="holder",
        )
    )
    boundary_spec: PDEBoundarySpec = field(
        default_factory=lambda: PDEBoundarySpec(
            terminal_condition_kind="expiry_payoff",
            lower_boundary_kind="vanilla_dirichlet",
            upper_boundary_kind="vanilla_linear_asymptote",
        )
    )
    option_type: str = "call"
    theta: float = 0.5
    helper_symbol: str = ""
    market_mapping: str = "equity_spot_discount_black_vol"
    compatibility_wrapper: str = "VanillaEquityPDEIR"


@dataclass(frozen=True)
class ExerciseLatticeIR(BaseFamilyLoweringIR):
    """Typed lowering payload for schedule-dependent strategic-rights lattice routes."""

    control_style: str = "identity"
    controller_role: str = "none"
    exercise_style: str = "none"
    event_program: EventProgramIR = field(default_factory=EventProgramIR)
    control_program: ControlProgramIR = field(default_factory=ControlProgramIR)
    helper_symbol: str = ""
    control_symbol: str = "resolve_lattice_exercise_policy_from_control_style"
    market_mapping: str = ""
    schedule_role: str = ""
    decision_phase: str = "decision"
    observable_ids: tuple[str, ...] = ()
    observable_types: tuple[str, ...] = ()
    state_field_names: tuple[str, ...] = ()
    derived_quantities: tuple[str, ...] = ()
    decision_dates: tuple[str, ...] = ()
    settlement_dates: tuple[str, ...] = ()


@dataclass(frozen=True)
class CorrelatedBasketMonteCarloIR(BaseFamilyLoweringIR):
    """Typed lowering payload for ranked-observation basket Monte Carlo routes."""

    market_binding_symbol: str = "resolve_basket_semantics"
    rate_conversion_symbol: str = "implied_zero_rate"
    state_process_symbol: str = "CorrelatedGBM"
    engine_symbol: str = "MonteCarloEngine"
    state_payoff_symbol: str = "build_ranked_observation_basket_state_payoff"
    expiry_payoff_symbol: str = "terminal_ranked_observation_basket_payoff"
    market_mapping: str = "basket_spots_vols_discount_correlation_to_resolved_semantics"
    controller_style: str = "identity"
    constituent_names: tuple[str, ...] = ()
    observation_dates: tuple[str, ...] = ()
    observable_ids: tuple[str, ...] = ()
    observable_types: tuple[str, ...] = ()
    automatic_event_names: tuple[str, ...] = ()
    state_field_names: tuple[str, ...] = ()
    state_tags: tuple[str, ...] = ()
    selection_rule: str = ""
    lock_rule: str = ""
    aggregation_rule: str = ""
    selection_count: int = 1
    schedule_role: str = "observation_dates"
    path_requirement_kind: str = "observation_snapshot_state"
    required_fixing_schedule: tuple[str, ...] = ()
    binding_sources: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class EventTriggeredTwoLeggedContractIR(BaseFamilyLoweringIR):
    """Typed lowering payload for explicit event-triggered two-legged routes."""

    pricing_mode: str = "analytical"
    schedule_builder_symbol: str = "build_period_schedule"
    event_grid_symbol: str = "build_default_event_grid"
    event_probability_symbol: str = "conditional_event_probabilities_from_curve"
    event_weight_symbol: str = "expected_first_event_weights"
    coupon_accrual_symbol: str = "CouponAccrual"
    protection_payment_symbol: str = "ProtectionPayment"
    scheduled_leg_symbol: str = "coupon_cashflow_pv"
    trigger_leg_symbol: str = "protection_payment_pv"
    market_mapping: str = "discount_curve_credit_curve_to_event_weighted_legs"
    schedule_role: str = "payment_dates"
    leg_semantics: tuple[str, ...] = ("scheduled_leg", "trigger_leg")
    payment_dates: tuple[str, ...] = ()
    observable_ids: tuple[str, ...] = ()
    observable_types: tuple[str, ...] = ()
    state_field_names: tuple[str, ...] = ()
    state_tags: tuple[str, ...] = ()


# Compatibility alias while the semantic surface migrates away from the product name.
CreditDefaultSwapIR = EventTriggeredTwoLeggedContractIR


@dataclass(frozen=True)
class NthToDefaultIR(BaseFamilyLoweringIR):
    """Typed lowering payload for explicit name-weighted rank-trigger routes."""

    pricing_mode: str = "analytical"
    market_binding_symbol: str = "resolve_credit_basket_inputs"
    rank_probability_symbol: str = "nth_to_default_probability"
    analytical_rank_weight_symbol: str = "exchangeable_ranked_event_expected_weight"
    default_time_sampler_symbol: str = "GaussianCopula"
    sampled_rank_symbol: str = "ranked_event_expected_weight"
    trigger_settlement_symbol: str = "TriggerSettlement"
    trigger_leg_symbol: str = "trigger_settlement_pv"
    market_mapping: str = "name_aligned_credit_exposure_to_terminal_ranked_settlement"
    schedule_role: str = "observation_dates"
    trigger_rank: int = 1
    reference_entities: tuple[str, ...] = ()
    reference_weights: tuple[float, ...] = ()
    credit_spread: float | None = None
    notional: float | None = None
    recovery: float | None = None
    correlation: float | None = None
    day_count: str = ""
    currency: str = ""
    copula_family: str = "gaussian"
    settlement_rule: str = "terminal_if_rank_triggers_by_maturity"
    valuation_measure: str = "terminal_protection_leg_pv"
    marginal_credit_policy: str = ""
    recovery_policy: str = ""
    correlation_policy: str = ""
    discounting_policy: str = ""
    spread_quote_convention: str = ""
    spread_to_hazard_mapping: str = ""
    premium_leg: str = "none"
    contract_profile: str = ""
    spread_risk_bump: float = 1.0e-4
    observation_dates: tuple[str, ...] = ()
    observable_ids: tuple[str, ...] = ()
    observable_types: tuple[str, ...] = ()
    state_field_names: tuple[str, ...] = ()
    state_tags: tuple[str, ...] = ()
    automatic_event_names: tuple[str, ...] = ()


FamilyLoweringIR = (
    AnalyticalBlack76IR
    | TransformPricingIR
    | TerminalBasketPricingIR
    | EventAwareMonteCarloIR
    | EventAwarePDEIR
    | VanillaEquityPDEIR
    | ExerciseLatticeIR
    | CorrelatedBasketMonteCarloIR
    | EventTriggeredTwoLeggedContractIR
    | NthToDefaultIR
)


@dataclass(frozen=True)
class FamilyIRMatchProfile:
    """Declarative family-IR match profile for one semantic slice."""

    semantic_id: str
    allowed_semantic_ids: tuple[str, ...] = ()
    allowed_instruments: tuple[str, ...] = ()
    allowed_payoff_families: tuple[str, ...] = ()
    allowed_product_instruments: tuple[str, ...] = ()
    allowed_product_payoff_families: tuple[str, ...] = ()
    allowed_exercise_styles: tuple[str, ...] = ()
    required_payoff_traits: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExerciseLatticeProfile:
    """Declarative exercise-lattice lowering profile for one semantic family."""

    match_profile: FamilyIRMatchProfile
    required_observables: tuple[str, ...]
    required_inputs: tuple[str, ...]
    helper_symbol: str
    market_mapping: str
    derived_quantities: tuple[str, ...]


_FAMILY_IR_MATCH_PROFILES = {
    "vanilla_european": FamilyIRMatchProfile(
        semantic_id="vanilla_option",
        allowed_instruments=("european_option",),
        allowed_payoff_families=("vanilla_option",),
        allowed_product_instruments=("european_option",),
        allowed_exercise_styles=("european",),
    ),
    "period_rate_option_strip": FamilyIRMatchProfile(
        semantic_id="period_rate_option_strip",
        allowed_semantic_ids=("period_rate_option_strip",),
        allowed_instruments=("cap", "floor"),
        allowed_payoff_families=("period_rate_option_strip",),
        allowed_product_instruments=("cap", "floor"),
        allowed_product_payoff_families=("period_rate_option_strip",),
    ),
    "ranked_observation_basket": FamilyIRMatchProfile(
        semantic_id="ranked_observation_basket",
        allowed_instruments=("basket_path_payoff",),
        allowed_payoff_families=("basket_path_payoff",),
        allowed_product_instruments=("basket_path_payoff",),
        allowed_product_payoff_families=("basket_path_payoff",),
        required_payoff_traits=("ranked_observation",),
    ),
    "credit_default_swap": FamilyIRMatchProfile(
        semantic_id="credit_default_swap",
        allowed_instruments=("cds",),
        allowed_payoff_families=(EVENT_TRIGGERED_TWO_LEGGED_CONTRACT_FAMILY,),
        allowed_product_instruments=("cds",),
        allowed_product_payoff_families=(EVENT_TRIGGERED_TWO_LEGGED_CONTRACT_FAMILY,),
    ),
    "nth_to_default": FamilyIRMatchProfile(
        semantic_id="nth_to_default",
        allowed_instruments=("nth_to_default",),
        allowed_payoff_families=("nth_to_default",),
        allowed_product_instruments=("nth_to_default",),
        allowed_product_payoff_families=("nth_to_default",),
    ),
}


_EXERCISE_LATTICE_PROFILES = (
    ExerciseLatticeProfile(
        match_profile=FamilyIRMatchProfile(
            semantic_id="callable_bond",
            allowed_instruments=("callable_bond",),
            allowed_product_instruments=("callable_bond",),
            allowed_exercise_styles=("issuer_call",),
        ),
        required_observables=("discount_curve", "cashflow_schedule"),
        required_inputs=("discount_curve", "black_vol_surface"),
        helper_symbol="",
        market_mapping="discount_curve_short_rate_calibration_event_contract_to_lattice",
        derived_quantities=(
            "call_schedule_steps",
            "coupon_accrual_fractions",
            "settlement_discount_factors",
        ),
    ),
    ExerciseLatticeProfile(
        match_profile=FamilyIRMatchProfile(
            semantic_id="rate_style_swaption",
            allowed_instruments=("swaption",),
            allowed_product_instruments=("swaption",),
            allowed_exercise_styles=("bermudan",),
        ),
        required_observables=("forward_rate", "discount_curve"),
        required_inputs=("discount_curve", "forward_curve", "black_vol_surface"),
        helper_symbol="",
        market_mapping="discount_curve_forward_par_rate_schedule_to_lattice",
        derived_quantities=(
            "exercise_schedule_steps",
            "payment_schedule_steps",
            "fixed_leg_continuation_observations",
            "payer_receiver_swap_values",
            "schedule_bound_forward_fixings",
            "par_rate_bindings",
            "swap_accrual_fractions",
            "settlement_discount_factors",
        ),
    ),
)


_TRANSFORM_TERMINAL_PAYOFF_KIND_BY_FAMILY = {
    "vanilla_option": "vanilla_terminal_payoff",
}


_TRANSFORM_HELPER_BINDINGS = {
    ("vanilla_option", "equity_diffusion"): "price_vanilla_equity_option_transform",
    ("vanilla_option", "stochastic_volatility"): "price_heston_option_transform",
}


_TRANSFORM_MARKET_MAPPINGS = {
    ("vanilla_option", "equity_diffusion"): "single_state_diffusion_transform_inputs",
    ("vanilla_option", "stochastic_volatility"): "heston_model_parameter_transform_inputs",
    ("", "stochastic_volatility"): "stochastic_vol_transform_inputs",
}


_MC_MARKET_MAPPINGS = {
    ("hull_white_1f", "swaption"): "discount_curve_forward_curve_black_vol_to_short_rate_mc",
    ("independent_lognormal_forward_marginals", "period_rate_option_strip"): "discount_curve_forward_curve_black_vol_to_rate_option_strip_mc",
    ("heston", "vanilla_option"): "heston_model_parameters_to_stochastic_vol_mc",
    ("local_vol_1d", ""): "equity_spot_discount_local_vol_to_mc",
    ("gbm_1d", ""): "equity_spot_discount_black_vol_to_mc",
}


_MC_HELPER_BINDINGS = {
    ("heston", "vanilla_option", "european"): "price_heston_option_monte_carlo",
    ("independent_lognormal_forward_marginals", "period_rate_option_strip", ""): "price_rate_cap_floor_strip_monte_carlo",
}


_MC_REDUCER_BINDINGS = {
    "swaption": ("discounted_swap_pv",),
    "period_rate_option_strip": ("period_option_cashflow_strip",),
    "vanilla_option": ("terminal_payoff",),
}


_MC_TERMINAL_ONLY_FAMILY_EXERCISE = frozenset(
    {
        ("vanilla_option", "european"),
    }
)


_MC_PAYOFF_REDUCER_OUTPUTS = {
    "swaption": ("swaption_exercise_payoff", "swaption_exercise_payoff"),
    "vanilla_option": ("terminal_payoff", "vanilla_option_payoff"),
    "period_rate_option_strip": ("period_option_cashflow_strip", "period_rate_option_strip_payoff"),
}


_PDE_BOUNDARY_BINDINGS = {
    "callable_fixed_income": PDEBoundarySpec(
        terminal_condition_kind="cashflow_terminal_value",
        lower_boundary_kind="short_rate_linear",
        upper_boundary_kind="short_rate_linear",
    ),
    "bond": PDEBoundarySpec(
        terminal_condition_kind="cashflow_terminal_value",
        lower_boundary_kind="short_rate_linear",
        upper_boundary_kind="short_rate_linear",
    ),
    "vanilla_option": PDEBoundarySpec(
        terminal_condition_kind="expiry_payoff",
        lower_boundary_kind="vanilla_dirichlet",
        upper_boundary_kind="vanilla_linear_asymptote",
    ),
}


_PDE_MARKET_MAPPINGS = {
    ("hull_white_1f", "callable_fixed_income"): "discount_curve_coupon_schedule_to_short_rate_pde",
    ("black_scholes_1d", ""): "equity_spot_discount_black_vol",
}


_PDE_HELPER_BINDINGS = {
    ("vanilla_option", "black_scholes_1d", "holder_max"): "price_event_aware_equity_option_pde",
    ("callable_fixed_income", "hull_white_1f", "issuer_min"): "price_callable_bond_pde",
}


def _matches_family_ir_profile(contract, product_ir, profile: FamilyIRMatchProfile) -> bool:
    """Return whether one semantic contract fits a declarative lowering profile."""
    instrument = str(getattr(product_ir, "instrument", "") or "").strip().lower()
    payoff_family = _canonical_semantic_family(getattr(product_ir, "payoff_family", ""))
    exercise_style = str(getattr(product_ir, "exercise_style", "") or "").strip().lower()
    product = getattr(contract, "product", None)
    product_instrument = str(getattr(product, "instrument_class", "") or "").strip().lower()
    product_payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    payoff_traits = {
        str(item).strip().lower()
        for item in getattr(product_ir, "payoff_traits", ()) or ()
    }
    semantic_id = _canonical_semantic_family(getattr(contract, "semantic_id", ""))
    allowed_semantic_ids = tuple(
        _canonical_semantic_family(item)
        for item in (profile.allowed_semantic_ids or (profile.semantic_id,))
    )
    if semantic_id not in allowed_semantic_ids:
        return False
    if profile.allowed_instruments and instrument not in profile.allowed_instruments:
        return False
    if profile.allowed_payoff_families and payoff_family not in profile.allowed_payoff_families:
        return False
    if profile.allowed_product_instruments and product_instrument not in profile.allowed_product_instruments:
        return False
    if profile.allowed_product_payoff_families and product_payoff_family not in profile.allowed_product_payoff_families:
        return False
    if profile.allowed_exercise_styles and exercise_style not in profile.allowed_exercise_styles:
        return False
    if profile.required_payoff_traits and not set(profile.required_payoff_traits).issubset(payoff_traits):
        return False
    return True


def _lookup_by_composite_key(bindings, *keys: str) -> str:
    """Return the first composite-key binding that matches, honoring empty wildcards."""
    normalized = tuple(str(key or "").strip().lower() for key in keys)
    if normalized in bindings:
        return bindings[normalized]
    for wildcard_count in range(1, len(normalized) + 1):
        for start in range(0, len(normalized) - wildcard_count + 1):
            wildcard = list(normalized)
            for index in range(start, start + wildcard_count):
                wildcard[index] = ""
            wildcard_key = tuple(wildcard)
            if wildcard_key in bindings:
                return bindings[wildcard_key]
    return ""


def _resolve_family_lowering_binding(
    route_id: str,
    *,
    product_ir,
    method: str | None = None,
) -> ResolvedBackendBindingSpec | None:
    """Resolve the typed binding surface used for family-lowering dispatch."""
    if not str(route_id or "").strip():
        return None
    from trellis.agent.backend_bindings import resolve_backend_binding_by_route_id

    return resolve_backend_binding_by_route_id(
        route_id,
        product_ir=product_ir,
        method=method,
    )


def _binding_symbols_for_role(
    binding_spec: ResolvedBackendBindingSpec | None,
    role: str,
) -> frozenset[str]:
    """Return normalized binding symbols for one primitive role."""
    if binding_spec is None:
        return frozenset()
    normalized_role = str(role or "").strip().lower()
    return frozenset(
        str(primitive.symbol or "").strip()
        for primitive in getattr(binding_spec, "primitives", ()) or ()
        if str(getattr(primitive, "role", "") or "").strip().lower() == normalized_role
        and str(getattr(primitive, "symbol", "") or "").strip()
    )


def _binding_has_role(
    binding_spec: ResolvedBackendBindingSpec | None,
    role: str,
) -> bool:
    """Return whether the binding surface exposes one primitive role."""
    return bool(_binding_symbols_for_role(binding_spec, role))


def _binding_has_symbol(
    binding_spec: ResolvedBackendBindingSpec | None,
    role: str,
    symbol: str,
) -> bool:
    """Return whether the binding surface exposes one exact primitive symbol."""
    return str(symbol or "").strip() in _binding_symbols_for_role(binding_spec, role)


def _binding_has_any_symbol(
    binding_spec: ResolvedBackendBindingSpec | None,
    role: str,
    *symbols: str,
) -> bool:
    """Return whether the binding surface exposes any symbol from the given role."""
    available = _binding_symbols_for_role(binding_spec, role)
    return any(str(symbol or "").strip() in available for symbol in symbols)


def _binding_supports_black76_analytical(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the Black76 analytical lane.

    QUA-794: the `analytical_black76` binding is guaranteed to be in the
    canonical catalog (`tests/test_agent/test_backend_bindings.py::
    test_binding_catalog_loads_core_route_backed_bindings`), so the
    historical `route_id == "analytical_black76" and binding_spec is None`
    fallback is now dead code and has been retired.  If a future lane reaches
    this function with `binding_spec is None`, that is a real binding-
    resolution failure that must be surfaced, not silently rescued.
    """
    del route_id  # retained for backwards-compatible call signature
    if _binding_has_all_symbols(binding_spec, "pricing_kernel", "black76_call", "black76_put"):
        return True
    if _binding_has_any_symbol(
        binding_spec,
        "route_helper",
        "price_rate_cap_floor_strip_analytical",
    ):
        return True
    return False


def _binding_has_all_symbols(
    binding_spec: ResolvedBackendBindingSpec | None,
    role: str,
    *symbols: str,
) -> bool:
    """Return whether the binding surface exposes all given role symbols."""
    available = _binding_symbols_for_role(binding_spec, role)
    return all(str(symbol or "").strip() in available for symbol in symbols)


def _binding_supports_transform_pricing(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the transform-pricing lane.

    QUA-794: the `transform_fft` binding is in the canonical catalog; the
    historical `route_id == "transform_fft" and binding_spec is None`
    fallback has been retired.
    """
    del route_id
    if _binding_has_role(binding_spec, "transform_pricer"):
        return True
    if _binding_has_symbol(
        binding_spec,
        "pricing_kernel",
        "hurd_zhou_spread_option_2d_fft",
    ):
        return True
    if _binding_has_any_symbol(
        binding_spec,
        "route_helper",
        "price_vanilla_equity_option_transform",
        "price_heston_option_transform",
    ):
        return True
    return False


def _binding_supports_terminal_basket(
    binding_spec: ResolvedBackendBindingSpec | None,
) -> bool:
    """Return whether a binding exposes raw terminal-basket composition."""
    if not _binding_has_symbol(
        binding_spec,
        "market_binding",
        "resolve_terminal_basket_inputs",
    ):
        return False
    return any(
        _binding_has_symbol(binding_spec, role, symbol)
        for role, symbol in (
            ("pricing_kernel", "two_asset_extremum_option_stulz"),
            ("pricing_kernel", "two_asset_spread_option_kirk"),
            ("payoff_kernel", "terminal_basket_option_payoff"),
            ("pricing_kernel", "hurd_zhou_spread_option_2d_fft"),
        )
    )


def _binding_supports_vanilla_equity_pde(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the vanilla-equity PDE lane.

    QUA-794 slice 2: ``vanilla_equity_theta_pde`` binding is in the
    canonical catalog; the historical
    ``route_id == "vanilla_equity_theta_pde" and binding_spec is None``
    fallback is dead code and has been retired.
    """
    del route_id
    return _binding_has_symbol(
        binding_spec,
        "market_binding",
        "resolve_single_state_diffusion_inputs",
    ) and _binding_has_symbol(
        binding_spec,
        "problem_builder",
        "build_event_aware_pde_problem",
    ) and _binding_has_symbol(
        binding_spec,
        "pricing_kernel",
        "solve_event_aware_pde",
    )


def _binding_supports_event_aware_pde(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the event-aware PDE lane.

    QUA-794 slice 2: ``pde_theta_1d`` binding is in the canonical
    catalog (plus QUA-880 migrated the route's constructive prose onto
    `lane_obligations`), so the historical
    ``route_id == "pde_theta_1d" and binding_spec is None`` fallback is
    dead code and has been retired.
    """
    del route_id
    if _binding_has_all_symbols(binding_spec, "grid", "Grid") and _binding_has_role(
        binding_spec,
        "spatial_operator",
    ) and _binding_has_role(binding_spec, "time_stepping"):
        return True
    if _binding_has_any_symbol(
        binding_spec,
        "route_helper",
        "price_event_aware_equity_option_pde",
        "price_callable_bond_pde",
    ):
        return True
    return False


def _binding_supports_event_aware_monte_carlo(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the bounded event-aware MC lane.

    QUA-794: `monte_carlo_paths` and `local_vol_monte_carlo` bindings are in
    the canonical catalog; the historical
    `route_id in {"monte_carlo_paths", "local_vol_monte_carlo"} and
    binding_spec is None` fallback has been retired.
    """
    del route_id
    if _binding_has_role(binding_spec, "monte_carlo_estimator") and _binding_has_role(
        binding_spec,
        "payoff_primitive",
    ):
        return True
    if all(
        _binding_has_role(binding_spec, role)
        for role in (
            "monte_carlo_estimator",
            "problem_builder",
            "process_binding",
            "settlement_payload",
        )
    ):
        return True
    if _binding_has_role(binding_spec, "path_simulation") and _binding_has_role(binding_spec, "state_process"):
        return True
    if _binding_has_any_symbol(
        binding_spec,
        "route_helper",
        "price_event_aware_monte_carlo",
        "price_heston_option_monte_carlo",
        "price_rate_cap_floor_strip_monte_carlo",
        "price_vanilla_equity_option_monte_carlo",
    ):
        return True
    return False


def _binding_supports_exercise_lattice(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the exercise-lattice lane.

    QUA-794 slice 2: ``exercise_lattice`` binding is in the canonical
    catalog; the historical ``route_id == "exercise_lattice" and
    binding_spec is None`` fallback is dead code and has been retired.
    """
    del route_id
    if _binding_has_role(binding_spec, "lattice_builder") and (
        _binding_has_role(binding_spec, "backward_induction")
        or _binding_has_symbol(binding_spec, "pricing_kernel", "price_on_lattice")
    ):
        return True
    if _binding_has_any_symbol(
        binding_spec,
        "route_helper",
        "price_vanilla_equity_option_tree",
        "price_callable_bond_tree",
        "price_bermudan_swaption_tree",
    ):
        return True
    return False


def _binding_supports_correlated_basket_monte_carlo(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the ranked-basket MC lane.

    QUA-794 slice 2: ``correlated_basket_monte_carlo`` binding is in the
    canonical catalog; the historical ``route_id ==
    "correlated_basket_monte_carlo" and binding_spec is None`` fallback
    is dead code and has been retired.
    """
    del route_id
    return bool(
        _binding_has_symbol(binding_spec, "market_binding", "resolve_basket_semantics")
        and _binding_has_symbol(binding_spec, "assembly_helper", "implied_zero_rate")
        and _binding_has_symbol(binding_spec, "state_process", "CorrelatedGBM")
        and _binding_has_symbol(binding_spec, "engine", "MonteCarloEngine")
        and _binding_has_symbol(
            binding_spec,
            "payoff_primitive",
            "build_ranked_observation_basket_state_payoff",
        )
        and _binding_has_symbol(
            binding_spec,
            "payoff_kernel",
            "terminal_ranked_observation_basket_payoff",
        )
    )


def _binding_supports_credit_default_swap(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding exposes the complete default-event substrate."""
    del route_id
    return bool(
        _binding_has_symbol(binding_spec, "schedule_builder", "build_period_schedule")
        and _binding_has_symbol(binding_spec, "event_grid", "build_default_event_grid")
        and _binding_has_symbol(
            binding_spec,
            "event_probability",
            "conditional_event_probabilities_from_curve",
        )
        and _binding_has_any_symbol(
            binding_spec,
            "numerical_evidence",
            "expected_first_event_weights",
            "sample_first_event_weights",
        )
        and _binding_has_symbol(binding_spec, "payoff_primitive", "CouponAccrual")
        and _binding_has_symbol(binding_spec, "payoff_primitive", "ProtectionPayment")
        and _binding_has_symbol(binding_spec, "scheduled_leg", "coupon_cashflow_pv")
        and _binding_has_symbol(binding_spec, "trigger_leg", "protection_payment_pv")
    )


def _binding_supports_nth_to_default(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> bool:
    """Return whether the binding surface fits the nth-to-default copula lane.

    QUA-794 slice 2: the collapsed ``credit_basket_nth_to_default`` binding
    is in the canonical catalog; the historical ``nth_to_default_monte_carlo``
    missing-binding fallback is dead code and has been retired.
    """
    del route_id
    common_surface = (
        _binding_has_symbol(binding_spec, "market_binding", "resolve_credit_basket_inputs")
        and _binding_has_symbol(binding_spec, "payoff_primitive", "TriggerSettlement")
        and _binding_has_symbol(binding_spec, "trigger_leg", "trigger_settlement_pv")
    )
    analytical_surface = _binding_has_symbol(
        binding_spec,
        "numerical_evidence",
        "nth_to_default_probability",
    ) and _binding_has_symbol(
        binding_spec,
        "rank_weight_aggregator",
        "exchangeable_ranked_event_expected_weight",
    )
    sampled_surface = (
        _binding_has_symbol(binding_spec, "default_time_sampler", "GaussianCopula")
        and _binding_has_symbol(
            binding_spec,
            "rank_weight_aggregator",
            "ranked_event_expected_weight",
        )
    )
    return common_surface and (analytical_surface or sampled_surface)


def _resolve_exercise_lattice_profile(contract, product_ir) -> ExerciseLatticeProfile | None:
    """Return the declared exercise-lattice lowering profile for one semantic contract."""
    for profile in _EXERCISE_LATTICE_PROFILES:
        if _matches_family_ir_profile(contract, product_ir, profile.match_profile):
            return profile
    return None


def build_family_lowering_ir(
    contract,
    *,
    route_id: str,
    route_family: str,
    product_ir,
    method: str | None = None,
    valuation_context=None,
    market_binding_spec=None,
) -> FamilyLoweringIR | None:
    """Build a typed family IR for migrated routes, else return ``None``."""
    binding_spec = _resolve_family_lowering_binding(
        route_id,
        product_ir=product_ir,
        method=method,
    )
    resolved_route_family = str(getattr(binding_spec, "route_family", "") or route_family)
    common_kwargs = _common_kwargs(
        contract,
        product_ir=product_ir,
        valuation_context=valuation_context,
        market_binding_spec=market_binding_spec,
        route_id=route_id,
        route_family=resolved_route_family,
    )

    if _is_terminal_basket_product(product_ir) and _binding_supports_terminal_basket(
        binding_spec
    ):
        return _build_terminal_basket_pricing_ir(
            binding_spec=binding_spec,
            method=method,
            **common_kwargs,
        )

    if _is_vanilla_european_contract(contract, product_ir):
        if _binding_supports_black76_analytical(binding_spec, route_id=route_id):
            option_type = _option_type_for_contract(contract)
            return AnalyticalBlack76IR(
                option_type=option_type,
                kernel_symbol="black76_put" if option_type == "put" else "black76_call",
                **common_kwargs,
            )

        if _binding_supports_transform_pricing(binding_spec, route_id=route_id):
            return _build_transform_pricing_ir(
                contract,
                product_ir=product_ir,
                **common_kwargs,
            )

        if _binding_supports_vanilla_equity_pde(binding_spec, route_id=route_id):
            control_program = _build_control_program(contract.product)
            return VanillaEquityPDEIR(
                option_type=_option_type_for_contract(contract),
                theta=0.5,
                control_program=control_program,
                operator_spec=PDEOperatorSpec(
                    operator_family="black_scholes_1d",
                    solver_family="theta_method",
                    stepping_scheme="theta_0.5",
                ),
                **common_kwargs,
            )
    if _is_period_rate_option_strip_contract(contract, product_ir) and _binding_supports_black76_analytical(
        binding_spec,
        route_id=route_id,
    ):
        option_type = _option_type_for_contract(contract)
        return AnalyticalBlack76IR(
            option_type=option_type,
            kernel_symbol="black76_put" if option_type == "put" else "black76_call",
            market_mapping="discount_curve_forward_curve_black_vol_to_caplet_strip",
            **common_kwargs,
        )
    if _binding_supports_event_aware_pde(binding_spec, route_id=route_id):
        return _build_event_aware_pde_ir(
            contract,
            product_ir=product_ir,
            **common_kwargs,
        )
    if _binding_supports_event_aware_monte_carlo(binding_spec, route_id=route_id):
        return _build_event_aware_monte_carlo_ir(
            contract,
            product_ir=product_ir,
            binding_spec=binding_spec,
            **common_kwargs,
        )

    if _binding_supports_exercise_lattice(binding_spec, route_id=route_id):
        return _build_exercise_lattice_ir(contract, product_ir=product_ir, **common_kwargs)
    if _binding_supports_correlated_basket_monte_carlo(binding_spec, route_id=route_id):
        return _build_correlated_basket_monte_carlo_ir(
            contract,
            product_ir=product_ir,
            market_binding_spec=market_binding_spec,
            **common_kwargs,
        )
    if _binding_supports_credit_default_swap(binding_spec, route_id=route_id):
        return _build_credit_default_swap_ir(
            contract,
            product_ir=product_ir,
            binding_spec=binding_spec,
            **common_kwargs,
        )
    if _binding_supports_nth_to_default(binding_spec, route_id=route_id):
        return _build_nth_to_default_ir(
            contract,
            product_ir=product_ir,
            binding_spec=binding_spec,
            **common_kwargs,
        )

    return None


def _is_terminal_basket_product(product_ir) -> bool:
    """Return whether ProductIR describes an ordinary two-asset terminal basket."""
    instrument = str(getattr(product_ir, "instrument", "") or "").strip().lower()
    payoff_family = str(
        getattr(product_ir, "payoff_family", "") or ""
    ).strip().lower()
    traits = {
        str(value or "").strip().lower()
        for value in getattr(product_ir, "payoff_traits", ()) or ()
    }
    return (
        instrument == "basket_option"
        and payoff_family == "basket_option"
        and "two_asset_terminal_basket" in traits
    )


def _build_terminal_basket_pricing_ir(
    *,
    binding_spec: ResolvedBackendBindingSpec,
    method: str | None,
    **common_kwargs,
) -> TerminalBasketPricingIR:
    """Project canonical binding primitives into typed terminal-basket IR."""
    primitives = tuple(
        primitive
        for primitive in getattr(binding_spec, "primitives", ()) or ()
        if not getattr(primitive, "excluded", False)
    )
    symbols_by_role: dict[str, tuple[str, ...]] = {}
    for role in {
        "pricing_kernel",
        "numerical_evidence",
        "payoff_kernel",
        "state_process",
        "engine",
        "characteristic_function",
    }:
        symbols_by_role[role] = tuple(
            str(primitive.symbol)
            for primitive in primitives
            if str(getattr(primitive, "role", "") or "") == role
        )
    algorithms = (
        symbols_by_role["pricing_kernel"]
        + symbols_by_role["numerical_evidence"]
    )
    normalized_method = str(method or "").strip().lower()
    if not normalized_method:
        normalized_method = str(
            getattr(binding_spec, "route_family", "") or ""
        ).strip().lower()
    return TerminalBasketPricingIR(
        method_family=normalized_method,
        algorithm_symbols=algorithms,
        process_symbol=next(iter(symbols_by_role["state_process"]), ""),
        engine_symbol=next(iter(symbols_by_role["engine"]), ""),
        payoff_symbol=next(
            iter(symbols_by_role["payoff_kernel"]),
            "terminal_basket_option_payoff",
        ),
        characteristic_symbol=next(
            iter(symbols_by_role["characteristic_function"]),
            "",
        ),
        **common_kwargs,
    )


def _common_kwargs(
    contract,
    *,
    product_ir,
    valuation_context,
    market_binding_spec,
    route_id: str,
    route_family: str,
) -> dict[str, object]:
    required_input_ids = _required_input_ids(contract, market_binding_spec)
    return dict(
        route_id=route_id,
        route_family=route_family,
        product_instrument=str(getattr(product_ir, "instrument", "")),
        payoff_family=_canonical_semantic_family(getattr(product_ir, "payoff_family", "")),
        required_input_ids=required_input_ids,
        market_data_requirements=frozenset(required_input_ids),
        timeline_roles=_timeline_roles_for_contract(contract),
        requested_outputs=_requested_outputs(valuation_context, market_binding_spec),
        reporting_currency=_reporting_currency(contract, valuation_context, market_binding_spec),
    )


def _build_control_program(product) -> ControlProgramIR:
    """Build the universal semantic control contract for one product."""
    protocol = getattr(product, "controller_protocol", None)
    return ControlProgramIR(
        control_style=_normalized_control_style(
            str(getattr(protocol, "controller_style", "identity") or "identity")
        ),
        controller_role=str(getattr(protocol, "controller_role", "") or "none").strip() or "none",
        decision_phase=str(getattr(protocol, "decision_phase", "") or "decision").strip() or "decision",
        schedule_role=str(getattr(protocol, "schedule_role", "") or "").strip(),
        exercise_style=str(getattr(product, "exercise_style", "") or "").strip(),
    )


def _build_event_program(
    product,
    *,
    control_program: ControlProgramIR,
) -> EventProgramIR:
    """Compile the universal semantic event timeline for one product."""
    buckets: dict[str, dict[str, object]] = {}

    def ensure_bucket(event_date: str) -> dict[str, object]:
        return buckets.setdefault(
            event_date,
            {
                "roles": [],
                "phases": [],
                "events": [],
                "seen": set(),
            },
        )

    def add_event(event_date: str, event: SemanticEventSpec) -> None:
        if not event_date:
            return
        bucket = ensure_bucket(event_date)
        if event.schedule_role and event.schedule_role not in bucket["roles"]:
            bucket["roles"].append(event.schedule_role)
        if event.phase and event.phase not in bucket["phases"]:
            bucket["phases"].append(event.phase)
        event_key = (
            str(event.event_name or ""),
            str(event.event_kind or ""),
            str(event.schedule_role or ""),
            str(event.phase or ""),
            str(event.value_semantics or ""),
            str(event.transform_kind or ""),
        )
        if event_key not in bucket["seen"]:
            bucket["events"].append(event)
            bucket["seen"].add(event_key)

    for observable in getattr(product, "observables", ()) or ():
        schedule_role = str(getattr(observable, "schedule_role", "") or "observation_dates").strip()
        phase = str(getattr(observable, "availability_phase", "") or "").strip()
        event_kind = _semantic_event_kind_for_observable(observable)
        if not phase:
            phase = _semantic_phase_for_event_kind(event_kind)
        transform_kind = (
            "add_cashflow"
            if event_kind == "coupon"
            else ""
        )
        for event_date in _timeline_dates_for_role(product, schedule_role):
            add_event(
                event_date,
                SemanticEventSpec(
                    event_name=str(
                        getattr(observable, "observable_id", "")
                        or getattr(observable, "observable_type", "")
                        or "observable"
                    ),
                    event_kind=event_kind,
                    schedule_role=schedule_role,
                    phase=phase,
                    value_semantics=str(
                        getattr(observable, "observable_id", "")
                        or getattr(observable, "observable_type", "")
                        or "observation"
                    ),
                    state_binding=_mc_state_binding_for_observable(
                        product,
                        str(getattr(observable, "observable_id", "") or ""),
                    ),
                    transform_kind=transform_kind,
                ),
            )

    if control_program.control_style in {"holder_max", "issuer_min"}:
        transform_kind = (
            "project_max"
            if control_program.control_style == "holder_max"
            else "project_min"
        )
        value_semantics = (
            "holder_exercise_projection"
            if control_program.control_style == "holder_max"
            else "issuer_call_projection"
        )
        schedule_role = control_program.schedule_role or "decision_dates"
        phase = control_program.decision_phase or "decision"
        for event_date in _timeline_dates_for_role(product, schedule_role):
            add_event(
                event_date,
                SemanticEventSpec(
                    event_name=value_semantics,
                    event_kind="exercise",
                    schedule_role=schedule_role,
                    phase=phase,
                    value_semantics=value_semantics,
                    state_binding="",
                    transform_kind=transform_kind,
                ),
            )

    for transition in getattr(getattr(product, "event_machine", None), "transitions", ()) or ():
        event_kind = _semantic_event_kind_for_transition(transition)
        schedule_role = _semantic_schedule_role_for_transition(
            product,
            event_kind=event_kind,
            control_program=control_program,
        )
        phase = _semantic_phase_for_event_kind(
            event_kind,
            default_phase=control_program.decision_phase or "decision",
        )
        action = str(
            getattr(getattr(transition, "action", None), "action_type", "")
            or getattr(transition, "name", "")
            or ""
        ).strip()
        transform_kind = _semantic_transform_kind_for_transition(
            transition,
            control_program=control_program,
        )
        for event_date in _timeline_dates_for_role(product, schedule_role):
            add_event(
                event_date,
                SemanticEventSpec(
                    event_name=str(getattr(transition, "name", "") or action or "event_transition"),
                    event_kind=event_kind,
                    schedule_role=schedule_role,
                    phase=phase,
                    value_semantics=action or str(getattr(transition, "name", "") or "event_transition"),
                    state_binding=str(getattr(transition, "to_state", "") or ""),
                    transform_kind=transform_kind,
                ),
            )

    for obligation in getattr(product, "obligations", ()) or ():
        is_valuation = getattr(obligation, "settlement_kind", "") == "valuation"
        if is_valuation and getattr(obligation, "settle_date_rule", "") != "exercise_date":
            raise ValueError("Valuation-only obligation lowering requires the exercise_date rule.")
        # A value determined at exercise is not a contractual settlement event.
        schedule_role = "decision_dates" if is_valuation else "settlement_dates"
        event_kind = "valuation" if is_valuation else "settlement"
        phase = (control_program.decision_phase or "decision") if is_valuation else "settlement"
        for event_date in _timeline_dates_for_role(product, schedule_role):
            add_event(
                event_date,
                SemanticEventSpec(
                    event_name=str(getattr(obligation, "obligation_id", "") or "settlement"),
                    event_kind=event_kind,
                    schedule_role=schedule_role,
                    phase=phase,
                    value_semantics=str(
                        getattr(obligation, "amount_expression", "")
                        or getattr(obligation, "obligation_id", "")
                        or "settlement"
                    ),
                    state_binding=str(getattr(obligation, "obligation_id", "") or ""),
                    transform_kind="",
                ),
            )

    timeline: list[SemanticEventTimeSpec] = []
    for event_date in sorted(buckets.keys()):
        bucket = buckets[event_date]
        timeline.append(
            SemanticEventTimeSpec(
                event_date=event_date,
                schedule_roles=tuple(bucket["roles"]),
                phase_sequence=tuple(bucket["phases"]),
                events=tuple(bucket["events"]),
            )
        )
    return EventProgramIR(timeline=tuple(timeline))


def _build_transform_pricing_ir(
    contract,
    *,
    product_ir,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> TransformPricingIR | None:
    """Build a typed transform family IR for bounded single-state terminal claims."""
    product = contract.product
    state_spec = _transform_state_spec_for_product(product)
    characteristic_spec = _transform_characteristic_spec_for_product(product)
    if not state_spec.state_variable or not characteristic_spec.characteristic_family:
        return None

    control_program = _build_control_program(product)
    if not _transform_supports_control_program(control_program):
        return None
    controller_role = str(control_program.controller_role or "holder").strip() or "holder"

    return TransformPricingIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        state_spec=state_spec,
        characteristic_spec=characteristic_spec,
        control_program=control_program,
        control_spec=TransformControlSpec(
            control_style="identity",
            controller_role=controller_role,
        ),
        terminal_payoff_kind=_transform_terminal_payoff_kind_for_product(product),
        strike_semantics="vanilla_strike",
        quote_semantics=_transform_quote_semantics_for_product(characteristic_spec),
        helper_symbol=_transform_helper_symbol_for_product(product, characteristic_spec),
        market_mapping=_transform_market_mapping_for_product(product, characteristic_spec),
        compatibility_wrapper="",
    )


def _transform_supports_control_program(control_program: ControlProgramIR) -> bool:
    """Return whether the bounded transform lane can safely lower one control program."""
    control_style = str(control_program.control_style or "identity").strip().lower()
    controller_role = str(control_program.controller_role or "none").strip().lower()
    if control_style not in {"identity", "holder_max"}:
        return False
    return controller_role in {"", "none", "holder"}


def _transform_state_spec_for_product(product) -> TransformStateSpec:
    """Infer the bounded transform state contract from semantic product metadata."""
    model_family = str(getattr(product, "model_family", "") or "").strip().lower()
    if model_family in {"equity", "equity_diffusion", "stochastic_volatility"}:
        return TransformStateSpec(
            state_variable="spot",
            dimension=1,
            state_tags=("terminal_markov",),
            coordinate_chart="spot",
        )
    return TransformStateSpec()


def _transform_characteristic_spec_for_product(
    product,
) -> TransformCharacteristicSpec:
    """Infer the bounded transform characteristic-function contract for one product."""
    model_family = str(getattr(product, "model_family", "") or "").strip().lower()
    if model_family in {"equity", "equity_diffusion"}:
        return TransformCharacteristicSpec(
            model_family="equity_diffusion",
            characteristic_family="gbm_log_spot",
            supported_methods=("fft", "cos"),
            backend_capability="helper_backed",
        )
    if model_family == "stochastic_volatility":
        return TransformCharacteristicSpec(
            model_family="stochastic_volatility",
            characteristic_family="heston_log_spot",
            supported_methods=("fft", "cos"),
            backend_capability="helper_backed",
        )
    return TransformCharacteristicSpec()


def _transform_terminal_payoff_kind_for_product(product) -> str:
    """Return the bounded terminal payoff kind for one transform family IR."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    return _TRANSFORM_TERMINAL_PAYOFF_KIND_BY_FAMILY.get(
        payoff_family,
        "compiled_terminal_payoff",
    )


def _transform_quote_semantics_for_product(
    characteristic_spec: TransformCharacteristicSpec,
) -> str:
    """Return a readable quote-semantics label for one transform family IR."""
    if characteristic_spec.model_family == "equity_diffusion":
        return "equity_black_vol_surface"
    if characteristic_spec.model_family == "stochastic_volatility":
        return "stochastic_vol_model_parameters"
    return "compiled_transform_quote_inputs"


def _transform_helper_symbol_for_product(
    product,
    characteristic_spec: TransformCharacteristicSpec,
) -> str:
    """Return the bounded helper symbol for transform routes when one exists."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    return _lookup_by_composite_key(
        _TRANSFORM_HELPER_BINDINGS,
        payoff_family,
        characteristic_spec.model_family,
    )


def _transform_market_mapping_for_product(
    product,
    characteristic_spec: TransformCharacteristicSpec,
) -> str:
    """Return a readable market-binding label for one transform family IR."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    mapping = _lookup_by_composite_key(
        _TRANSFORM_MARKET_MAPPINGS,
        payoff_family,
        characteristic_spec.model_family,
    )
    return mapping or "compiled_transform_inputs"


def _build_event_aware_monte_carlo_ir(
    contract,
    *,
    product_ir,
    binding_spec: ResolvedBackendBindingSpec | None = None,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> EventAwareMonteCarloIR | None:
    """Build a typed event-aware Monte Carlo IR for bounded single-state contracts."""
    product = contract.product
    if bool(getattr(product, "multi_asset", False)):
        return None

    control_program = _build_control_program(product)
    control_spec = _mc_control_spec_for_product(product)
    if control_spec is None or control_spec.control_style != "identity":
        return None

    state_spec = _mc_state_spec_for_product(product)
    process_spec = _mc_process_spec_for_product(
        product,
        binding_spec=binding_spec,
        route_id=route_id,
    )
    if not state_spec.state_variable or not process_spec.process_family:
        return None

    event_program = EventProgramIR()
    if not _mc_uses_terminal_only_contract(product):
        event_program = _build_event_program(product, control_program=control_program)
    event_timeline = _project_event_program_to_mc_timeline(event_program)
    if bool(getattr(product, "schedule_dependence", False)) and not event_timeline:
        return None

    path_requirement_spec = _mc_path_requirement_spec_for_product(
        product,
        event_timeline=event_timeline,
    )
    payoff_reducer_spec = _mc_payoff_reducer_spec_for_product(
        product,
        event_timeline=event_timeline,
    )

    return EventAwareMonteCarloIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        state_spec=state_spec,
        process_spec=process_spec,
        event_program=event_program,
        control_program=control_program,
        path_requirement_spec=path_requirement_spec,
        payoff_reducer_spec=payoff_reducer_spec,
        control_spec=control_spec,
        measure_spec=MCMeasureSpec(
            measure_family=(
                "period_payment_forward" if _mc_uses_forward_marginal_strip(product)
                else "risk_neutral"
            ),
            numeraire_binding=(
                "payment_date_discount_factor" if _mc_uses_forward_marginal_strip(product)
                else "discount_curve"
            ),
        ),
        event_timeline=event_timeline,
        event_specs=tuple(
            event
            for bucket in event_timeline
            for event in bucket.events
        ),
        helper_symbol=_mc_helper_symbol_for_product(product, process_spec),
        market_mapping=_mc_market_mapping_for_product(product, process_spec),
        compatibility_wrapper="",
    )


def _mc_uses_forward_marginal_strip(product) -> bool:
    """Identify the cap/floor helper, which samples no short-rate or joint path."""
    return (
        getattr(product, "semantic_id", "") == "period_rate_option_strip"
        and getattr(product, "payoff_family", "") == "period_rate_option_strip"
        and getattr(product, "instrument_class", "") in {"cap", "floor"}
        and getattr(product, "exercise_style", "") == "none"
    )


def _mc_uses_terminal_only_contract(product) -> bool:
    """Return whether the product should lower onto a terminal-only MC contract."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    exercise_style = str(getattr(product, "exercise_style", "") or "").strip().lower()
    return (payoff_family, exercise_style) in _MC_TERMINAL_ONLY_FAMILY_EXERCISE


def _mc_control_spec_for_product(product) -> MCControlSpec | None:
    """Return the bounded control contract for event-aware Monte Carlo lowering."""
    protocol = getattr(product, "controller_protocol", None)
    controller_role = str(getattr(protocol, "controller_role", "") or "none").strip() or "none"
    exercise_style = str(getattr(product, "exercise_style", "") or "").strip().lower()
    if exercise_style == "european":
        return MCControlSpec(
            control_style="identity",
            controller_role=controller_role or "holder",
        )
    control_style = _normalized_control_style(
        str(getattr(protocol, "controller_style", "identity") or "identity")
    )
    if control_style != "identity":
        return None
    return MCControlSpec(
        control_style="identity",
        controller_role=controller_role,
    )


def _mc_state_spec_for_product(product) -> MCStateSpec:
    """Infer the bounded Monte Carlo state contract from semantic metadata."""
    if _mc_uses_forward_marginal_strip(product):
        return MCStateSpec(
            state_variable="forward_rate",
            dimension=1,
            state_tags=("independent_fixing_marginals",),
            state_layout="scalar",
        )
    model_family = str(getattr(product, "model_family", "") or "").strip().lower()
    state_tags = _tuple_unique(("terminal_markov", *_state_tags(product)))
    if model_family in {"interest_rate", "short_rate"}:
        return MCStateSpec(
            state_variable="short_rate",
            dimension=1,
            state_tags=state_tags,
            state_layout="scalar",
        )
    if model_family in {"equity", "equity_diffusion"}:
        return MCStateSpec(
            state_variable="spot",
            dimension=1,
            state_tags=state_tags,
            state_layout="scalar",
        )
    if model_family == "stochastic_volatility":
        return MCStateSpec(
            state_variable="spot_variance",
            dimension=2,
            state_tags=_tuple_unique((*state_tags, "factor_state")),
            state_layout="vector",
        )
    return MCStateSpec()


def _mc_process_spec_for_product(
    product,
    *,
    binding_spec: ResolvedBackendBindingSpec | None = None,
    route_id: str,
) -> MCProcessSpec:
    """Infer the bounded Monte Carlo process contract from semantic metadata."""
    if _mc_uses_forward_marginal_strip(product):
        return MCProcessSpec(
            process_family="independent_lognormal_forward_marginals",
            simulation_scheme="exact_lognormal",
            process_tags=("antithetic", "no_joint_forward_process"),
        )
    if _binding_has_symbol(binding_spec, "state_process", "LocalVol") or _binding_has_symbol(
        binding_spec,
        "pricing_kernel",
        "local_vol_european_vanilla_price",
    ):
        return MCProcessSpec(
            process_family="local_vol_1d",
            simulation_scheme="euler_local_vol",
        )
    # QUA-794 slice 2: ``local_vol_monte_carlo`` binding is in the
    # canonical catalog, so the historical ``route_id ==
    # "local_vol_monte_carlo" and binding_spec is None`` process-config
    # fallback is dead code.  The primary path (lines above) already
    # detects the local-vol pricing_kernel binding directly.
    del route_id  # retained for call-site compatibility; unused after catalog coverage
    model_family = str(getattr(product, "model_family", "") or "").strip().lower()
    if model_family in {"interest_rate", "short_rate"}:
        return MCProcessSpec(
            process_family="hull_white_1f",
            simulation_scheme="exact_ou",
        )
    if model_family in {"equity", "equity_diffusion"}:
        return MCProcessSpec(
            process_family="gbm_1d",
            simulation_scheme="exact_lognormal",
        )
    if model_family == "stochastic_volatility":
        return MCProcessSpec(
            process_family="heston",
            simulation_scheme="heston_qe_or_euler",
        )
    return MCProcessSpec()


def _mc_market_mapping_for_product(product, process_spec: MCProcessSpec) -> str:
    """Return a readable market-binding label for the bounded MC family IR."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    mapping = _lookup_by_composite_key(
        _MC_MARKET_MAPPINGS,
        process_spec.process_family,
        payoff_family,
    )
    return mapping or "compiled_event_aware_monte_carlo_inputs"


def _mc_helper_symbol_for_product(product, process_spec: MCProcessSpec) -> str:
    """Return a family-level helper symbol when one comprehensive kit exists."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    exercise_style = str(getattr(product, "exercise_style", "") or "").strip().lower()
    return _lookup_by_composite_key(
        _MC_HELPER_BINDINGS,
        process_spec.process_family,
        payoff_family,
        exercise_style,
    )


def _build_mc_event_timeline(product) -> tuple[MCEventTimeSpec, ...]:
    """Backward-compatible MC event projection from the universal event program."""
    event_program = _build_event_program(
        product,
        control_program=_build_control_program(product),
    )
    return _project_event_program_to_mc_timeline(event_program)


def _timeline_dates_for_role(product, schedule_role: str) -> tuple[str, ...]:
    """Return the event dates attached to one semantic schedule role."""
    if not schedule_role:
        return ()
    timeline = getattr(product, "timeline", None)
    dates = tuple(getattr(timeline, schedule_role, ()) or ())
    if dates:
        return dates
    if schedule_role == "observation_dates":
        return tuple(getattr(product, "observation_schedule", ()) or ())
    primary_role = str(getattr(getattr(product, "implementation_hints", None), "primary_schedule_role", "") or "").strip()
    if schedule_role == primary_role:
        return tuple(getattr(product, "observation_schedule", ()) or ())
    return ()


def _semantic_event_kind_for_observable(observable) -> str:
    """Map one semantic observable onto the universal event vocabulary."""
    observable_type = str(getattr(observable, "observable_type", "") or "").strip().lower()
    if observable_type == "cashflow_schedule":
        return "coupon"
    return "observation"


def _mc_state_binding_for_observable(product, observable_id: str) -> str:
    """Return the state field names that derive from one semantic observable."""
    bound_fields = [
        str(getattr(field, "field_name", "") or "").strip()
        for field in getattr(product, "state_fields", ()) or ()
        if observable_id in tuple(getattr(field, "source_observables", ()) or ())
    ]
    return ",".join(field for field in bound_fields if field)


def _semantic_event_kind_for_transition(transition) -> str:
    """Map one semantic event transition onto the universal event vocabulary."""
    action = str(getattr(getattr(transition, "action", None), "action_type", "") or "").strip().lower()
    label = str(getattr(transition, "name", "") or "").strip().lower()
    declared_kind = str(getattr(transition, "event_kind", "") or "").strip().lower()
    text = action or label or declared_kind
    if "settle" in text:
        return "settlement"
    if "coupon" in text:
        return "coupon"
    if "exercise" in text or text.startswith("price_"):
        return "exercise"
    if "barrier" in text:
        return "barrier"
    if declared_kind and declared_kind != "observation":
        return declared_kind
    return "observation"


def _semantic_schedule_role_for_transition(
    product,
    *,
    event_kind: str,
    control_program: ControlProgramIR,
) -> str:
    """Return the semantic schedule role used for one transition event kind."""
    if event_kind == "settlement":
        return "settlement_dates"
    if event_kind == "coupon":
        return _cashflow_schedule_role(product)
    if event_kind == "exercise":
        return control_program.schedule_role or "decision_dates"
    if str(getattr(product, "exercise_style", "") or "").strip().lower() == "european":
        return "observation_dates"
    primary_role = str(getattr(getattr(product, "implementation_hints", None), "primary_schedule_role", "") or "").strip()
    return primary_role or "observation_dates"


def _semantic_phase_for_event_kind(
    event_kind: str,
    *,
    default_phase: str = "observation",
) -> str:
    """Return the universal timeline phase used for one semantic event kind."""
    if event_kind == "settlement":
        return "settlement"
    if event_kind == "coupon":
        return "determination"
    if event_kind == "exercise":
        return default_phase or "decision"
    return "observation"


def _semantic_transform_kind_for_transition(
    transition,
    *,
    control_program: ControlProgramIR,
) -> str:
    """Return any universal transform implied by one semantic transition."""
    action = str(getattr(getattr(transition, "action", None), "action_type", "") or "").strip().lower()
    name = str(getattr(transition, "name", "") or "").strip().lower()
    text = action or name
    if text in {"record_barrier_hit", "state_remap", "reset_state"}:
        return "state_remap"
    if "coupon" in text:
        return "add_cashflow"
    return ""


def _project_event_program_to_mc_timeline(
    event_program: EventProgramIR,
) -> tuple[MCEventTimeSpec, ...]:
    """Project the universal event program onto the bounded MC event timeline."""
    timeline: list[MCEventTimeSpec] = []
    for bucket in event_program.timeline:
        events = tuple(
            MCEventSpec(
                event_name=event.event_name,
                event_kind=event.event_kind,
                schedule_role=event.schedule_role,
                phase=event.phase,
                value_semantics=event.value_semantics,
                state_binding=event.state_binding,
            )
            for event in bucket.events
            if str(event.transform_kind or "").strip() not in {"project_max", "project_min"}
        )
        if not events:
            continue
        phases = tuple(
            phase
            for phase in bucket.phase_sequence
            if phase != "decision"
        )
        schedule_roles = tuple(
            role
            for role in bucket.schedule_roles
            if role != "decision_dates"
        )
        timeline.append(
            MCEventTimeSpec(
                event_date=bucket.event_date,
                schedule_roles=schedule_roles or bucket.schedule_roles,
                phase_sequence=phases or bucket.phase_sequence,
                events=events,
            )
        )
    return tuple(timeline)


def _mc_path_requirement_spec_for_product(
    product,
    *,
    event_timeline: tuple[MCEventTimeSpec, ...],
) -> MCPathRequirementSpec:
    """Infer the reduced-state contract needed by the bounded MC family."""
    if _mc_uses_forward_marginal_strip(product):
        return MCPathRequirementSpec(
            requirement_kind="independent_fixing_marginals",
            snapshot_schedule_role="observation_dates",
            reducer_kinds=_mc_reducer_kinds_for_product(product),
            replay_mode="independent_periods",
            stored_fields=("forward_rate",),
        )
    if event_timeline:
        requirement_kind = "event_replay"
        replay_mode = "deterministic_timeline"
    else:
        requirement_kind = "terminal_only"
        replay_mode = "none"
    primary_role = str(getattr(getattr(product, "implementation_hints", None), "primary_schedule_role", "") or "").strip()
    reducer_kinds = _mc_reducer_kinds_for_product(product)
    return MCPathRequirementSpec(
        requirement_kind=requirement_kind,
        snapshot_schedule_role=primary_role or "observation_dates",
        reducer_kinds=reducer_kinds,
        replay_mode=replay_mode,
        stored_fields=tuple(
            str(getattr(field, "field_name", "") or "").strip()
            for field in getattr(product, "state_fields", ()) or ()
            if str(getattr(field, "field_name", "") or "").strip()
        ),
    )


def _mc_reducer_kinds_for_product(product) -> tuple[str, ...]:
    """Return bounded reduced-state helper names for one semantic product."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    return _MC_REDUCER_BINDINGS.get(payoff_family, ())


def _mc_payoff_reducer_spec_for_product(
    product,
    *,
    event_timeline: tuple[MCEventTimeSpec, ...],
) -> MCPayoffReducerSpec:
    """Infer the payoff-reducer contract for one bounded MC family instance."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    reducer_profile = _MC_PAYOFF_REDUCER_OUTPUTS.get(payoff_family)
    if reducer_profile is not None:
        reducer_kind, output_semantics = reducer_profile
        if payoff_family in {"swaption", "period_rate_option_strip"}:
            dependencies = tuple(
                event.event_name
                for bucket in event_timeline
                for event in bucket.events
            )
            return MCPayoffReducerSpec(
                reducer_kind=reducer_kind,
                output_semantics=output_semantics,
                event_dependencies=dependencies,
            )
        return MCPayoffReducerSpec(
            reducer_kind=reducer_kind,
            output_semantics=output_semantics,
        )
    return MCPayoffReducerSpec(
        reducer_kind="compiled_schedule_payoff",
        output_semantics=payoff_family or "compiled_payoff",
    )


def _pde_boundary_spec_for_product(product) -> PDEBoundarySpec:
    """Infer the bounded terminal/boundary contract for one PDE family IR."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    return _PDE_BOUNDARY_BINDINGS.get(
        payoff_family,
        PDEBoundarySpec(
            terminal_condition_kind="compiled_terminal_value",
            lower_boundary_kind="default",
            upper_boundary_kind="default",
        ),
    )


def _pde_market_mapping_for_product(product, operator_spec: PDEOperatorSpec) -> str:
    """Return a readable market-binding label for the bounded PDE family IR."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    mapping = _lookup_by_composite_key(
        _PDE_MARKET_MAPPINGS,
        operator_spec.operator_family,
        payoff_family,
    )
    return mapping or "compiled_event_aware_pde_inputs"


def _pde_helper_symbol_for_product(
    product,
    operator_spec: PDEOperatorSpec,
    control_style: str,
) -> str:
    """Return a bounded helper symbol for migrated event-aware PDE proof slices."""
    payoff_family = _canonical_semantic_family(getattr(product, "payoff_family", ""))
    return _lookup_by_composite_key(
        _PDE_HELPER_BINDINGS,
        payoff_family,
        operator_spec.operator_family,
        control_style,
    )


def _exercise_lattice_profile_for_product(contract, product_ir) -> ExerciseLatticeProfile | None:
    """Return the exercise-lattice lowering profile for one semantic product."""
    return _resolve_exercise_lattice_profile(contract, product_ir)


def _build_exercise_lattice_ir(
    contract,
    *,
    product_ir,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> ExerciseLatticeIR | None:
    """Build the tranche-1 exercise-lattice family IR."""
    profile = _exercise_lattice_profile_for_product(contract, product_ir)
    if profile is None:
        return None

    product = contract.product
    protocol = product.controller_protocol
    control_style = _normalized_control_style(protocol.controller_style)
    control_program = _build_control_program(product)
    event_program = _build_event_program(product, control_program=control_program)
    _validate_exercise_lattice_control(product.exercise_style, control_style)
    _validate_exercise_lattice_timing(product)

    observable_ids = tuple(item.observable_id for item in product.observables)
    observable_types = tuple(item.observable_type for item in product.observables)
    state_field_names = tuple(item.field_name for item in product.state_fields)
    _require_observables(
        product,
        required_types=profile.required_observables,
        route_name="Exercise-lattice",
    )
    _require_required_inputs(
        required_input_ids,
        required=profile.required_inputs,
        route_name="Exercise-lattice",
    )
    return ExerciseLatticeIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        control_style=control_style,
        controller_role=str(protocol.controller_role or ""),
        exercise_style=str(product.exercise_style or ""),
        event_program=event_program,
        control_program=control_program,
        helper_symbol=profile.helper_symbol,
        market_mapping=profile.market_mapping,
        schedule_role=str(protocol.schedule_role or ""),
        decision_phase=str(protocol.decision_phase or "decision"),
        observable_ids=observable_ids,
        observable_types=observable_types,
        state_field_names=state_field_names,
        derived_quantities=profile.derived_quantities,
        decision_dates=tuple(product.timeline.decision_dates),
        settlement_dates=tuple(product.timeline.settlement_dates),
    )


def _pde_state_spec_for_product(product) -> PDEStateSpec:
    """Infer a bounded PDE state contract from semantic product metadata."""
    model_family = str(getattr(product, "model_family", "") or "").strip().lower()
    if model_family in {"interest_rate", "short_rate"}:
        return PDEStateSpec(
            state_variable="short_rate",
            dimension=1,
            state_tags=("terminal_markov", "recombining_safe"),
            coordinate_chart="short_rate",
        )
    if model_family in {"equity", "equity_diffusion"}:
        return PDEStateSpec(
            state_variable="spot",
            dimension=1,
            state_tags=("terminal_markov", "recombining_safe"),
            coordinate_chart="spot",
        )
    return PDEStateSpec()


def _pde_operator_spec_for_product(product) -> PDEOperatorSpec:
    """Infer a bounded PDE operator contract from semantic product metadata."""
    model_family = str(getattr(product, "model_family", "") or "").strip().lower()
    if model_family in {"interest_rate", "short_rate"}:
        return PDEOperatorSpec(
            operator_family="hull_white_1f",
            solver_family="theta_method",
            stepping_scheme="theta_0.5",
        )
    if model_family in {"equity", "equity_diffusion"}:
        return PDEOperatorSpec(
            operator_family="black_scholes_1d",
            solver_family="theta_method",
            stepping_scheme="theta_0.5",
        )
    return PDEOperatorSpec()


def _build_event_aware_pde_ir(
    contract,
    *,
    product_ir,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> EventAwarePDEIR | None:
    """Build a typed event-aware PDE IR for bounded schedule-driven contracts."""
    product = contract.product
    if not bool(getattr(product, "schedule_dependence", False)):
        return None

    control_program = _build_control_program(product)
    state_spec = _pde_state_spec_for_product(product)
    operator_spec = _pde_operator_spec_for_product(product)
    if not state_spec.state_variable or not operator_spec.operator_family:
        return None

    control_style = control_program.control_style
    event_program = _build_event_program(product, control_program=control_program)
    event_timeline = _project_event_program_to_pde_timeline(event_program)
    if not event_timeline:
        return None

    return EventAwarePDEIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        state_spec=state_spec,
        operator_spec=operator_spec,
        event_program=event_program,
        control_program=control_program,
        control_spec=PDEControlSpec(
            control_style=control_style,
            controller_role=str(getattr(getattr(product, "controller_protocol", None), "controller_role", "none") or "none"),
        ),
        boundary_spec=_pde_boundary_spec_for_product(product),
        event_timeline=event_timeline,
        event_transforms=tuple(
            transform
            for bucket in event_timeline
            for transform in bucket.transforms
        ),
        helper_symbol=_pde_helper_symbol_for_product(product, operator_spec, control_style),
        market_mapping=_pde_market_mapping_for_product(product, operator_spec),
        compatibility_wrapper="",
    )


def _build_pde_event_timeline(
    product,
    *,
    control_style: str,
) -> tuple[PDEEventTimeSpec, ...]:
    """Backward-compatible PDE event projection from the universal event program."""
    event_program = _build_event_program(
        product,
        control_program=ControlProgramIR(control_style=control_style),
    )
    return _project_event_program_to_pde_timeline(event_program)


def _project_event_program_to_pde_timeline(
    event_program: EventProgramIR,
) -> tuple[PDEEventTimeSpec, ...]:
    """Project the universal event program onto the bounded PDE event timeline."""
    timeline: list[PDEEventTimeSpec] = []
    for bucket in event_program.timeline:
        transforms = tuple(
            PDEEventTransformSpec(
                transform_kind=event.transform_kind,
                schedule_role=event.schedule_role,
                value_semantics=event.value_semantics,
                state_mapping_symbol=event.state_binding,
            )
            for event in bucket.events
            if str(event.transform_kind or "").strip()
        )
        if not transforms:
            continue
        timeline.append(
            PDEEventTimeSpec(
                event_date=bucket.event_date,
                schedule_roles=tuple(
                    role
                    for role in bucket.schedule_roles
                    if any(
                        str(event.schedule_role or "").strip() == role
                        and str(event.transform_kind or "").strip()
                        for event in bucket.events
                    )
                ) or bucket.schedule_roles,
                phase_sequence=tuple(
                    phase
                    for phase in bucket.phase_sequence
                    if any(
                        str(event.phase or "").strip() == phase
                        and str(event.transform_kind or "").strip()
                        for event in bucket.events
                    )
                ) or bucket.phase_sequence,
                transforms=transforms,
            )
        )
    return tuple(timeline)


def _cashflow_schedule_role(product) -> str:
    """Return the semantic schedule role used for deterministic cashflow events."""
    for observable in getattr(product, "observables", ()) or ():
        if str(getattr(observable, "observable_type", "") or "").strip().lower() == "cashflow_schedule":
            schedule_role = str(getattr(observable, "schedule_role", "") or "").strip()
            if schedule_role:
                return schedule_role
    return "determination_dates"


def _build_correlated_basket_monte_carlo_ir(
    contract,
    *,
    product_ir,
    market_binding_spec,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> CorrelatedBasketMonteCarloIR | None:
    """Build the tranche-1 ranked-observation basket Monte Carlo family IR."""
    if not _is_ranked_observation_basket_contract(contract, product_ir):
        return None

    product = contract.product
    control_style = _normalized_control_style(product.controller_protocol.controller_style)
    if control_style != "identity":
        raise ValueError(
            "Ranked-observation basket Monte Carlo semantics must remain event-driven "
            "and cannot declare a strategic controller."
        )
    _validate_ranked_observation_basket_timing(product)
    _require_observables(
        product,
        required_types=("spot_vector", "simple_return"),
        route_name="Ranked-observation basket Monte Carlo",
    )
    _require_required_inputs(
        required_input_ids,
        required=("discount_curve", "underlier_spots", "black_vol_surface", "correlation_matrix"),
        route_name="Ranked-observation basket Monte Carlo",
    )
    _require_state_tags(
        product,
        required=("pathwise_only", "remaining_pool", "locked_cashflow_state"),
        route_name="Ranked-observation basket Monte Carlo",
    )
    automatic_event_names = _automatic_event_names(product)
    if not automatic_event_names:
        raise ValueError(
            "Ranked-observation basket Monte Carlo semantics require typed event-machine "
            "transitions for automatic basket state updates."
        )

    return CorrelatedBasketMonteCarloIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        controller_style=control_style,
        constituent_names=tuple(product.constituents),
        observation_dates=tuple(product.timeline.observation_dates or product.observation_schedule),
        observable_ids=tuple(item.observable_id for item in product.observables),
        observable_types=tuple(item.observable_type for item in product.observables),
        automatic_event_names=automatic_event_names,
        state_field_names=tuple(item.field_name for item in product.state_fields),
        state_tags=_state_tags(product),
        selection_rule=str(product.selection_operator or ""),
        lock_rule=str(product.lock_rule or ""),
        aggregation_rule=str(product.aggregation_rule or ""),
        selection_count=max(int(product.selection_count or 1), 1),
        required_fixing_schedule=tuple(product.timeline.observation_dates or product.observation_schedule),
        binding_sources=_binding_sources(market_binding_spec, required_input_ids),
    )


def _credit_default_swap_pricing_mode(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> str:
    """Return the CDS pricing mode implied by the binding surface."""
    del route_id
    if _binding_has_symbol(
        binding_spec,
        "numerical_evidence",
        "sample_first_event_weights",
    ):
        return "monte_carlo"
    return "analytical"


def _credit_default_swap_event_weight_symbol(
    binding_spec: ResolvedBackendBindingSpec | None,
    *,
    route_id: str,
) -> str:
    """Return the first-event weighting primitive implied by the binding."""
    del route_id
    if _binding_has_symbol(
        binding_spec,
        "numerical_evidence",
        "sample_first_event_weights",
    ):
        return "sample_first_event_weights"
    return "expected_first_event_weights"


def _build_credit_default_swap_ir(
    contract,
    *,
    product_ir,
    binding_spec: ResolvedBackendBindingSpec | None = None,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> EventTriggeredTwoLeggedContractIR | None:
    """Build the structural two-legged event-contract IR for explicit CDS composition."""
    if not _is_credit_default_swap_contract(contract, product_ir):
        return None

    product = contract.product
    control_style = _normalized_control_style(product.controller_protocol.controller_style)
    if control_style != "identity":
        raise ValueError(
            "Credit-default-swap semantics must remain automatic and cannot declare a strategic controller."
        )
    _require_observables(
        product,
        required_types=("credit_curve", "cashflow_schedule"),
        route_name="Credit-default-swap",
    )
    _require_required_inputs(
        required_input_ids,
        required=("discount_curve", "credit_curve"),
        route_name="Credit-default-swap",
    )

    event_weight_symbol = _credit_default_swap_event_weight_symbol(
        binding_spec,
        route_id=route_id,
    )
    pricing_mode = _credit_default_swap_pricing_mode(binding_spec, route_id=route_id)
    state_tags = (
        ("pathwise_only", "schedule_state")
        if pricing_mode == "monte_carlo"
        else ("terminal_markov", "schedule_state")
    )

    return EventTriggeredTwoLeggedContractIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        pricing_mode=pricing_mode,
        event_weight_symbol=event_weight_symbol,
        payment_dates=tuple(product.timeline.observation_dates or product.observation_schedule),
        observable_ids=tuple(item.observable_id for item in product.observables),
        observable_types=tuple(item.observable_type for item in product.observables),
        state_field_names=tuple(item.field_name for item in product.state_fields),
        state_tags=state_tags,
    )


def _build_nth_to_default_ir(
    contract,
    *,
    product_ir,
    binding_spec: ResolvedBackendBindingSpec | None = None,
    route_id: str,
    route_family: str,
    product_instrument: str,
    payoff_family: str,
    required_input_ids: tuple[str, ...],
    market_data_requirements: frozenset[str],
    timeline_roles: frozenset[TimelineRole],
    requested_outputs: tuple[str, ...],
    reporting_currency: str,
) -> NthToDefaultIR | None:
    """Build the typed nth-to-default family IR for primitive copula routes."""
    if not _is_nth_to_default_contract(contract, product_ir):
        return None

    product = contract.product
    control_style = _normalized_control_style(product.controller_protocol.controller_style)
    if control_style != "identity":
        raise ValueError(
            "Nth-to-default semantics must remain automatic and cannot declare a strategic controller."
        )
    _require_observables(
        product,
        required_types=("credit_curve",),
        route_name="Nth-to-default",
    )
    _require_required_inputs(
        required_input_ids,
        required=("discount_curve", "credit_curve"),
        route_name="Nth-to-default",
    )
    _require_state_tags(
        product,
        required=("pathwise_only", "remaining_pool", "schedule_state"),
        route_name="Nth-to-default",
    )

    reference_entities = tuple(product.constituents)
    if len(reference_entities) < 2:
        raise ValueError(
            "Nth-to-default semantics require at least two reference entities."
        )
    trigger_rank = max(int(product.selection_count or 1), 1)
    if trigger_rank > len(reference_entities):
        raise ValueError(
            "Nth-to-default trigger rank cannot exceed the reference-entity pool."
        )

    automatic_event_names = _automatic_event_names(product)
    if not automatic_event_names:
        raise ValueError(
            "Nth-to-default semantics require typed event-machine transitions for default-order tracking."
        )

    pricing_mode = (
        "monte_carlo"
        if _binding_has_symbol(binding_spec, "default_time_sampler", "GaussianCopula")
        else "analytical"
    )
    term_fields = dict(getattr(product, "term_fields", {}) or {})
    explicit_weights = tuple(float(weight) for weight in (term_fields.get("basket_weights") or ()))
    reference_weights = explicit_weights or tuple(1.0 for _ in reference_entities)
    credit_spread_value = term_fields.get("spread")
    credit_spread = None if credit_spread_value is None else float(credit_spread_value)
    notional_value = term_fields.get("notional")
    recovery_value = term_fields.get("recovery")
    correlation_value = term_fields.get("correlation")

    return NthToDefaultIR(
        route_id=route_id,
        route_family=route_family,
        product_instrument=product_instrument,
        payoff_family=payoff_family,
        required_input_ids=required_input_ids,
        market_data_requirements=market_data_requirements,
        timeline_roles=timeline_roles,
        requested_outputs=requested_outputs,
        reporting_currency=reporting_currency,
        pricing_mode=pricing_mode,
        trigger_rank=trigger_rank,
        reference_entities=reference_entities,
        reference_weights=reference_weights,
        credit_spread=credit_spread,
        notional=None if notional_value is None else float(notional_value),
        recovery=None if recovery_value is None else float(recovery_value),
        correlation=None if correlation_value is None else float(correlation_value),
        day_count=str(term_fields.get("day_count") or ""),
        currency=str(term_fields.get("currency") or reporting_currency or ""),
        copula_family=str(term_fields.get("copula_family") or "gaussian"),
        settlement_rule=str(term_fields.get("settlement_rule") or ""),
        valuation_measure=str(term_fields.get("valuation_measure") or ""),
        marginal_credit_policy=str(term_fields.get("marginal_credit_policy") or ""),
        recovery_policy=str(term_fields.get("recovery_policy") or ""),
        correlation_policy=str(term_fields.get("correlation_policy") or ""),
        discounting_policy=str(term_fields.get("discounting_policy") or ""),
        spread_quote_convention=str(term_fields.get("spread_quote_convention") or ""),
        spread_to_hazard_mapping=str(term_fields.get("spread_to_hazard_mapping") or ""),
        premium_leg=str(term_fields.get("premium_leg") or ""),
        contract_profile=str(term_fields.get("contract_profile") or ""),
        spread_risk_bump=float(term_fields.get("spread_risk_bump") or 1.0e-4),
        observation_dates=tuple(product.timeline.observation_dates or product.observation_schedule),
        observable_ids=tuple(item.observable_id for item in product.observables),
        observable_types=tuple(item.observable_type for item in product.observables),
        state_field_names=tuple(item.field_name for item in product.state_fields),
        state_tags=_state_tags(product),
        automatic_event_names=automatic_event_names,
    )


def _is_vanilla_european_contract(contract, product_ir) -> bool:
    """Whether the semantic contract fits the tranche-1 vanilla family IR slice."""
    return _matches_family_ir_profile(
        contract,
        product_ir,
        _FAMILY_IR_MATCH_PROFILES["vanilla_european"],
    )


def _is_period_rate_option_strip_contract(contract, product_ir) -> bool:
    """Whether the semantic contract fits the cap/floor strip family IR slice."""
    return _matches_family_ir_profile(
        contract,
        product_ir,
        _FAMILY_IR_MATCH_PROFILES["period_rate_option_strip"],
    )


def _is_tranche_one_exercise_lattice_contract(contract, product_ir) -> bool:
    """Whether the semantic contract fits the tranche-1 exercise-lattice slice."""
    return _resolve_exercise_lattice_profile(contract, product_ir) is not None


def _is_ranked_observation_basket_contract(contract, product_ir) -> bool:
    """Whether the semantic contract fits the tranche-1 ranked-observation basket slice."""
    return _matches_family_ir_profile(
        contract,
        product_ir,
        _FAMILY_IR_MATCH_PROFILES["ranked_observation_basket"],
    )


def _is_credit_default_swap_contract(contract, product_ir) -> bool:
    """Whether the semantic contract fits the single-name CDS family IR slice."""
    return _matches_family_ir_profile(
        contract,
        product_ir,
        _FAMILY_IR_MATCH_PROFILES["credit_default_swap"],
    )


def _is_nth_to_default_contract(contract, product_ir) -> bool:
    """Whether the semantic contract fits the nth-to-default family IR slice."""
    return _matches_family_ir_profile(
        contract,
        product_ir,
        _FAMILY_IR_MATCH_PROFILES["nth_to_default"],
    )


def _required_input_ids(contract, market_binding_spec) -> tuple[str, ...]:
    if market_binding_spec is not None and getattr(market_binding_spec, "bindings", None):
        return tuple(binding.input_id for binding in market_binding_spec.bindings if not getattr(binding, "optional", False))
    return tuple(item.input_id for item in contract.market_data.required_inputs)


def _requested_outputs(valuation_context, market_binding_spec) -> tuple[str, ...]:
    if market_binding_spec is not None and getattr(market_binding_spec, "requested_outputs", ()):
        return tuple(market_binding_spec.requested_outputs)
    if valuation_context is not None and getattr(valuation_context, "requested_outputs", ()):
        return tuple(valuation_context.requested_outputs)
    return ()


def _reporting_currency(contract, valuation_context, market_binding_spec) -> str:
    if market_binding_spec is not None and getattr(market_binding_spec, "reporting_currency", ""):
        return str(market_binding_spec.reporting_currency)
    if valuation_context is not None and getattr(valuation_context, "reporting_policy", None) is not None:
        currency = getattr(valuation_context.reporting_policy, "reporting_currency", "")
        if currency:
            return str(currency)
    conventions = getattr(contract.product, "conventions", None)
    if conventions is None:
        return ""
    return str(
        getattr(conventions, "reporting_currency", "")
        or getattr(conventions, "payment_currency", "")
        or ""
    )


def _timeline_roles_for_contract(contract) -> frozenset[TimelineRole]:
    """Infer the route-relevant timeline roles for one semantic contract."""
    roles: set[TimelineRole] = set()
    product = contract.product
    if (
        product.schedule_dependence
        or product.observation_schedule
        or tuple(getattr(getattr(product, "timeline", None), "observation_dates", ()) or ())
        or tuple(getattr(product, "observables", ()) or ())
    ):
        roles.add(TimelineRole.OBSERVATION)
    if (
        product.exercise_style
        and product.exercise_style != "none"
    ) or tuple(getattr(getattr(product, "timeline", None), "decision_dates", ()) or ()):
        roles.add(TimelineRole.EXERCISE)
    if _typed_settlement_rules(product) or tuple(getattr(getattr(product, "timeline", None), "settlement_dates", ()) or ()):
        roles.add(TimelineRole.SETTLEMENT)
    if _has_typed_payment_semantics(product):
        roles.add(TimelineRole.PAYMENT)
    return frozenset(roles)


def _option_type_for_contract(contract) -> str:
    """Resolve a coarse call/put label from the semantic contract."""
    product = contract.product
    if hasattr(product, "option_type"):
        option_type = str(getattr(product, "option_type")).strip().lower()
        if option_type in {"call", "put"}:
            return option_type
    term_fields = dict(getattr(product, "term_fields", {}) or {})
    option_type = str(term_fields.get("option_type", "")).strip().lower()
    if option_type in {"call", "put"}:
        return option_type
    description = str(getattr(contract, "description", "")).lower()
    if re.search(r"\bput\b", description):
        return "put"
    return "call"


def _normalized_control_style(control_style: str) -> str:
    style = str(control_style or "identity").strip().lower()
    if style not in {"identity", "holder_max", "issuer_min"}:
        raise ValueError(
            "Exercise-lattice family lowering only supports controller styles "
            "'identity', 'holder_max', and 'issuer_min'."
        )
    return style


def _validate_exercise_lattice_control(exercise_style: str, control_style: str) -> None:
    style = str(exercise_style or "none").strip().lower()
    expected = {
        "issuer_call": "issuer_min",
        "bermudan": "holder_max",
        "european": "identity",
        "none": "identity",
    }.get(style)
    if expected is None:
        raise ValueError(
            f"Unsupported exercise-lattice exercise style '{exercise_style}'."
        )
    if control_style != expected:
        raise ValueError(
            "Exercise-lattice control style does not match product exercise style: "
            f"{control_style!r} vs expected {expected!r} for {style!r}."
        )


def _validate_exercise_lattice_timing(product) -> None:
    phase_order = tuple(str(item).strip().lower() for item in product.timeline.phase_order)
    phase_positions = {phase: idx for idx, phase in enumerate(phase_order)}
    observation_phase = _observable_phase(product)
    decision_phase = str(product.controller_protocol.decision_phase or "decision").strip().lower()
    settlement_phase = "settlement"
    for phase in (observation_phase, decision_phase, settlement_phase):
        if phase not in phase_positions:
            raise ValueError(
                f"Exercise-lattice phase order is missing required phase '{phase}'."
            )
    if phase_positions[observation_phase] > phase_positions[decision_phase]:
        raise ValueError(
            "Exercise-lattice semantics require observation/fixing before strategic decision."
        )
    if phase_positions[decision_phase] > phase_positions[settlement_phase]:
        raise ValueError(
            "Exercise-lattice semantics require decision/notice before settlement."
        )

    decision_dates = tuple(product.timeline.decision_dates)
    settlement_dates = tuple(product.timeline.settlement_dates)
    if decision_dates and settlement_dates and min(settlement_dates) < min(decision_dates):
        raise ValueError(
            "Exercise-lattice semantics require settlement on or after the first decision date."
        )


def _validate_ranked_observation_basket_timing(product) -> None:
    phase_order = tuple(str(item).strip().lower() for item in product.timeline.phase_order)
    phase_positions = {phase: idx for idx, phase in enumerate(phase_order)}
    required_phases = ("observation", "determination", "settlement", "state_update")
    for phase in required_phases:
        if phase not in phase_positions:
            raise ValueError(
                f"Ranked-observation basket phase order is missing required phase '{phase}'."
            )
    if phase_positions["observation"] > phase_positions["determination"]:
        raise ValueError(
            "Ranked-observation basket semantics require observation before determination."
        )
    if phase_positions["determination"] > phase_positions["settlement"]:
        raise ValueError(
            "Ranked-observation basket semantics require determination before settlement."
        )
    if phase_positions["settlement"] > phase_positions["state_update"]:
        raise ValueError(
            "Ranked-observation basket semantics require settlement before state update."
        )
    if tuple(product.timeline.decision_dates):
        raise ValueError(
            "Ranked-observation basket semantics cannot declare strategic decision dates."
        )


def _observable_phase(product) -> str:
    if product.observables:
        return str(product.observables[0].availability_phase or "observation").strip().lower()
    return "observation"


def _require_observables(
    product,
    *,
    required_types: tuple[str, ...],
    route_name: str = "Semantic route",
) -> None:
    available = {str(item.observable_type or "").strip().lower() for item in product.observables}
    missing = [item for item in required_types if item not in available]
    if missing:
        raise ValueError(
            f"{route_name} semantics are missing required typed observables: "
            + ", ".join(missing)
        )


def _require_required_inputs(
    required_input_ids: tuple[str, ...],
    *,
    required: tuple[str, ...],
    route_name: str = "Semantic route",
) -> None:
    available = {str(item).strip() for item in required_input_ids}
    missing = [item for item in required if item not in available]
    if missing:
        raise ValueError(
            f"{route_name} semantics are missing required market inputs: "
            + ", ".join(missing)
        )


def _automatic_event_names(product) -> tuple[str, ...]:
    if getattr(product, "event_machine", None) is None:
        return ()
    transitions = getattr(product.event_machine, "transitions", ())
    names = [str(getattr(item, "name", "")).strip() for item in transitions if getattr(item, "name", "")]
    return tuple(name for name in names if name)


def _typed_settlement_rules(product) -> tuple[str, ...]:
    """Return typed settlement rules emitted by obligations, deduplicated in order."""
    rules: list[str] = []
    for obligation in getattr(product, "obligations", ()) or ():
        if getattr(obligation, "settlement_kind", "") == "valuation":
            continue
        rule = str(getattr(obligation, "settle_date_rule", "")).strip()
        if rule and rule not in rules:
            rules.append(rule)
    return tuple(rules)


def _has_typed_payment_semantics(product) -> bool:
    """Return whether typed observables or obligations imply payment timing."""
    observable_types = {
        str(getattr(item, "observable_type", "")).strip().lower()
        for item in getattr(product, "observables", ()) or ()
    }
    if "cashflow_schedule" in observable_types:
        return True
    payoff_traits = {
        str(item).strip().lower()
        for item in getattr(product, "payoff_traits", ()) or ()
    }
    if "fixed_coupons" in payoff_traits or "floating_coupons" in payoff_traits:
        return True
    return any(
        "coupon" in str(getattr(obligation, "amount_expression", "")).strip().lower()
        for obligation in getattr(product, "obligations", ()) or ()
    )


def _state_tags(product) -> tuple[str, ...]:
    tags: list[str] = []
    for state_field in product.state_fields:
        for tag in getattr(state_field, "tags", ()):
            text = str(tag).strip()
            if text and text not in tags:
                tags.append(text)
    return tuple(tags)


def _require_state_tags(product, *, required: tuple[str, ...], route_name: str) -> None:
    available = set(_state_tags(product))
    missing = [item for item in required if item not in available]
    if missing:
        raise ValueError(
            f"{route_name} semantics are missing required state tags: " + ", ".join(missing)
        )


def _binding_sources(market_binding_spec, required_input_ids: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    if market_binding_spec is None or not getattr(market_binding_spec, "bindings", None):
        return tuple((input_id, "") for input_id in required_input_ids)
    by_id = {
        str(binding.input_id): str(getattr(binding, "binding_source", "") or "")
        for binding in market_binding_spec.bindings
        if not getattr(binding, "optional", False)
    }
    return tuple((input_id, by_id.get(input_id, "")) for input_id in required_input_ids)
