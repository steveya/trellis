"""The existing caplet helper is admitted without implying a joint-forward model."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from trellis.agent.build_gate import evaluate_pre_generation_gate
from trellis.agent.route_registry import evaluate_route_admissibility, find_route_by_id
from trellis.agent.semantic_contract_compiler import compile_semantic_contract
from trellis.agent.semantic_contracts import make_period_rate_option_strip_contract


def _blueprint(instrument_class="cap", *, term_fields=None):
    return compile_semantic_contract(
        make_period_rate_option_strip_contract(
            description="Uninformative label",
            instrument_class=instrument_class,
            observation_schedule=("2025-02-15", "2025-05-15"),
            preferred_method="monte_carlo",
            term_fields=term_fields,
        ),
        preferred_method="monte_carlo",
    )


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
def test_forward_marginal_cap_floor_passes_ordinary_route_and_generation_gate(
    instrument_class,
):
    blueprint = _blueprint(instrument_class)
    route = find_route_by_id("monte_carlo_paths")
    decision = evaluate_route_admissibility(route, semantic_blueprint=blueprint)
    assert decision.ok, decision.failures
    plan = SimpleNamespace(primitive_plan=SimpleNamespace(route=route.id))
    gate = evaluate_pre_generation_gate(None, plan, semantic_blueprint=blueprint)
    assert gate.decision == "proceed", gate.reason


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
@pytest.mark.parametrize(
    "control",
    [
        "n_steps",
        "mean_reversion",
        "a",
        "sigma",
        "discount_curve",
        "forward_curve",
        "vol",
        "is_payer",
        "shift",
        "sabr",
    ],
)
@pytest.mark.parametrize("value", [None, 0, 1])
def test_forward_marginal_profile_rejects_explicit_ignored_helper_controls(
    instrument_class,
    control,
    value,
):
    blueprint = _blueprint(instrument_class, term_fields={control: value})
    route = find_route_by_id("monte_carlo_paths")
    failure = f"unsupported_forward_marginal_profile:ignored_control:{control}"
    decision = evaluate_route_admissibility(route, semantic_blueprint=blueprint)
    assert decision.ok is False
    assert failure in decision.failures
    plan = SimpleNamespace(primitive_plan=SimpleNamespace(route=route.id))
    gate = evaluate_pre_generation_gate(None, plan, semantic_blueprint=blueprint)
    assert gate.decision == "block"
    assert failure in gate.route_admissibility_failures


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
@pytest.mark.parametrize(
    "field,value",
    [
        ("cap_strike", 0.04),
        ("floor_strike", 0.02),
        ("call_price", 0),
        ("call_strike", 100),
        ("exercise_dates", ("2025-02-15",)),
        ("call_dates", ("2025-05-15",)),
        ("exercise_dates", ()),
        ("floor_strike", None),
    ],
)
def test_plain_marginal_strip_blocks_collar_and_callable_terms_before_generation(
    instrument_class, field, value,
):
    blueprint = _blueprint(instrument_class, term_fields={"strike": 0.03, field: value})
    route = find_route_by_id("monte_carlo_paths")
    decision = evaluate_route_admissibility(route, semantic_blueprint=blueprint)
    failure = f"unsupported_forward_marginal_profile:{field}"
    assert not decision.ok
    assert failure in decision.failures
    plan = SimpleNamespace(primitive_plan=SimpleNamespace(route=route.id))
    gate = evaluate_pre_generation_gate(None, plan, semantic_blueprint=blueprint)
    assert gate.decision == "block"
    assert failure in gate.route_admissibility_failures


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
@pytest.mark.parametrize("field", ["cap_floor", "instrument_class"])
@pytest.mark.parametrize("value", [None, "collar", "opposite"])
def test_marginal_strip_rejects_contradictory_instrument_alias(instrument_class, field, value):
    from trellis.agent.executor import _hydrate_spec_schema_defaults_from_semantics
    from trellis.agent.planner import STATIC_SPECS

    if value == "opposite":
        value = "floor" if instrument_class == "cap" else "cap"
    blueprint = _blueprint(instrument_class, term_fields={field: value})
    route = find_route_by_id("monte_carlo_paths")
    plan = SimpleNamespace(primitive_plan=SimpleNamespace(route=route.id))
    gate = evaluate_pre_generation_gate(None, plan, semantic_blueprint=blueprint)
    assert gate.decision == "block"
    assert f"unsupported_forward_marginal_profile:{field}" in gate.route_admissibility_failures
    for key in ("period_rate_option_strip", instrument_class):
        with pytest.raises(ValueError, match=field):
            _hydrate_spec_schema_defaults_from_semantics(
                STATIC_SPECS[key], semantic_contract=blueprint.contract,
            )


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
@pytest.mark.parametrize("explicit", [False, True])
def test_marginal_strip_hydrates_declared_instrument_with_or_without_alias(
    instrument_class, explicit,
):
    from trellis.agent.executor import _hydrate_spec_schema_defaults_from_semantics
    from trellis.agent.planner import STATIC_SPECS

    terms = {"cap_floor": instrument_class} if explicit else {}
    blueprint = _blueprint(instrument_class, term_fields=terms)
    route = find_route_by_id("monte_carlo_paths")
    assert evaluate_route_admissibility(route, semantic_blueprint=blueprint).ok
    schema = _hydrate_spec_schema_defaults_from_semantics(
        STATIC_SPECS["period_rate_option_strip"], semantic_contract=blueprint.contract,
    )
    assert next(f.default for f in schema.fields if f.name == "instrument_class") == instrument_class


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
def test_forward_marginal_profile_retains_exercised_sampling_controls(instrument_class):
    blueprint = _blueprint(
        instrument_class,
        term_fields={"n_paths": 100000, "seed": 42, "model_time_day_count": "ACT/365"},
    )
    route = find_route_by_id("monte_carlo_paths")
    decision = evaluate_route_admissibility(route, semantic_blueprint=blueprint)
    assert decision.ok, decision.failures


@pytest.mark.parametrize("key,value", [
    ("n_paths", 0), ("n_paths", -1), ("n_paths", False), ("n_paths", 1.5),
    ("seed", True), ("seed", -1), ("seed", 2**32), ("seed", 0.5),
])
def test_invalid_sampling_controls_block_ordinary_admission(key, value):
    decision = evaluate_route_admissibility(
        find_route_by_id("monte_carlo_paths"),
        semantic_blueprint=_blueprint(term_fields={key: value}),
    )
    assert not decision.ok
    assert any(key in reason for reason in decision.failures)


@pytest.mark.parametrize("instrument_class", ["cap", "floor"])
@pytest.mark.parametrize("model_clock", ["ACT/360", "ACT/ACT ISDA", None, 0])
def test_forward_marginal_profile_rejects_incompatible_model_clock(
    instrument_class, model_clock,
):
    blueprint = _blueprint(
        instrument_class, term_fields={"model_time_day_count": model_clock},
    )
    route = find_route_by_id("monte_carlo_paths")
    failure = "unsupported_forward_marginal_profile:model_time_day_count"
    decision = evaluate_route_admissibility(route, semantic_blueprint=blueprint)
    assert decision.ok is False
    assert failure in decision.failures
    plan = SimpleNamespace(primitive_plan=SimpleNamespace(route=route.id))
    gate = evaluate_pre_generation_gate(None, plan, semantic_blueprint=blueprint)
    assert gate.decision == "block"
    assert failure in gate.route_admissibility_failures


@pytest.mark.parametrize(
    "section,field,value",
    [
        ("product", "instrument_class", "swaption"),
        ("product", "exercise_style", "bermudan"),
        ("product", "model_family", "equity_diffusion"),
        ("product", "payoff_family", "path_dependent_rate_option"),
        ("product", "term_fields", {"mc_distribution": "joint_forward_process"}),
        ("product", "term_fields", {"model": "normal"}),
        ("product", "term_fields", {"sampling": "pseudo_random"}),
        ("family", "product_instrument", "floor"),
        ("family", "helper_symbol", "price_event_aware_monte_carlo"),
        ("family", "calibration_binding", object()),
        ("state_spec", "state_variable", "short_rate"),
        ("state_spec", "dimension", 2),
        ("state_spec", "state_tags", ("terminal_markov",)),
        ("state_spec", "state_layout", "vector"),
        ("process_spec", "process_family", "hull_white_1f"),
        ("process_spec", "simulation_scheme", "exact_ou"),
        ("process_spec", "process_tags", ()),
        ("path_requirement_spec", "requirement_kind", "full_path"),
        ("path_requirement_spec", "snapshot_schedule_role", "decision_dates"),
        ("path_requirement_spec", "replay_mode", "deterministic_timeline"),
        ("path_requirement_spec", "reducer_kinds", ("running_average",)),
        ("path_requirement_spec", "stored_fields", ("short_rate",)),
        ("payoff_reducer_spec", "reducer_kind", "compiled_schedule_payoff"),
        ("payoff_reducer_spec", "output_semantics", "joint_forward_payoff"),
        ("control_spec", "control_style", "issuer_call"),
        ("measure_spec", "measure_family", "risk_neutral"),
        ("measure_spec", "numeraire_binding", "discount_curve"),
        ("blueprint", "calibration_step", object()),
    ],
)
def test_forward_marginal_profile_mismatches_honestly_block_before_generation(
    section, field, value
):
    blueprint = _blueprint()
    if section == "product":
        blueprint = replace(
            blueprint,
            contract=replace(
                blueprint.contract,
                product=replace(blueprint.contract.product, **{field: value}),
            ),
        )
    elif section == "blueprint":
        blueprint = replace(blueprint, **{field: value})
    else:
        family = blueprint.dsl_lowering.family_ir
        if section == "family":
            family = replace(family, **{field: value})
        else:
            family = replace(
                family, **{section: replace(getattr(family, section), **{field: value})}
            )
        blueprint = replace(
            blueprint, dsl_lowering=replace(blueprint.dsl_lowering, family_ir=family)
        )
    route = find_route_by_id("monte_carlo_paths")
    decision = evaluate_route_admissibility(route, semantic_blueprint=blueprint)
    assert not decision.ok
    assert any(
        failure.startswith("unsupported_forward_marginal_profile:")
        for failure in decision.failures
    )
    plan = SimpleNamespace(primitive_plan=SimpleNamespace(route=route.id))
    gate = evaluate_pre_generation_gate(None, plan, semantic_blueprint=blueprint)
    assert gate.decision == "block"
    assert gate.route_admissibility_failures == decision.failures
