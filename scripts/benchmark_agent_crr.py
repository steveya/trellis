"""Time warm American put evaluations, excluding agent generation and imports."""
from argparse import ArgumentParser
from datetime import date
import json
from math import isclose
import platform
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace

from trellis import _native
from trellis.agent.executor import _generate_skeleton, _materialize_deterministic_exact_binding_module
from trellis.agent.planner import SPECIALIZED_SPECS
from trellis.core.market_state import MarketState
from trellis.curves.yield_curve import YieldCurve
from trellis.instruments._agent import buildapayoff as checked
from trellis.models.equity_option_tree import price_vanilla_equity_option_tree
from trellis.models.trees import algebra
from trellis.models.vol_surface import FlatVol


def generated_put(terms, steps):
    plan = SimpleNamespace(lane_exact_binding_refs=(), primitive_plan=None,
                           method="rate_tree", instrument_type="american_option")
    schema = SPECIALIZED_SPECS["american_put_tree"]
    artifact = _materialize_deterministic_exact_binding_module(
        _generate_skeleton(schema, "American put", generation_plan=plan),
        plan, comparison_target="crr_tree",
    )
    namespace = {}
    exec(compile(artifact.code, "<generated-crr>", "exec"), namespace)
    return namespace[schema.class_name](namespace[schema.spec_name](**terms, tree_steps=steps))


def measure(fn, batch, *, expected=None):
    value = fn()
    if expected is not None and not isclose(value, expected, rel_tol=0, abs_tol=1e-11):
        raise AssertionError((value, expected))
    samples = []
    for _ in range(9):
        start = perf_counter_ns()
        for _ in range(batch):
            fn()
        samples.append((perf_counter_ns() - start) / batch / 1e6)
    return dict(ms=median(samples), batch=batch, samples=samples)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=500)
    n = parser.parse_args().steps
    if n <= 0 or n > 2000:
        parser.error("use 1 to 2000 steps for the dense reference")
    if _native.crr is None or not _native.enabled():
        parser.error("build and enable the CRR extension first")
    market = MarketState(as_of=date(2024, 11, 15), settlement=None,
                         discount=YieldCurve.flat(.05), vol_surface=FlatVol(.2))
    terms = dict(spot=100., strike=100., expiry_date=date(2025, 11, 15), notional=1.)
    spec = checked.AmericanPutEquityTreeSpec("ABC", rate_index=None, num_steps=n, **terms)
    adapter = checked.AmericanPutEquityTreePayoff(spec)
    fresh = generated_put(terms, n)
    scalar = SimpleNamespace(**terms, exercise_style="american", option_type="put")

    def resolve():
        return checked.resolve_single_state_diffusion_inputs(market, spec)

    r = resolve()

    def compile_recipe():
        recipe = algebra.equity_tree(model_family="crr", strike=r.strike, option_type=r.option_type)
        return algebra.compile_lattice_recipe(algebra.with_control(recipe, "american"))

    topology, mesh, model, contract = compile_recipe()

    def build_dense():
        return algebra.build_lattice(topology, mesh, model, spot=r.spot, rate=r.rate,
                                     dividend_yield=r.dividend_yield, sigma=r.sigma,
                                     maturity=r.maturity, n_steps=n)

    lat = build_dense()
    ref = algebra.value_on_lattice(lat, contract).root_value
    arrays = (lat._states, lat._discounts, lat._probs)
    results = {
        "resolve": measure(resolve, 100),
        "compile": measure(compile_recipe, 100),
        "dense_build": measure(build_dense, 1),
    }
    for key, fn in {
        "dense_rollback": lambda: algebra.price_on_lattice(lat, contract),
        "dense_build_and_price": lambda: algebra.price_on_lattice(build_dense(), contract),
        "scalar": lambda: price_vanilla_equity_option_tree(market, scalar, n_steps=n),
        "adapter": lambda: adapter.evaluate(market),
        "generated": lambda: fresh.evaluate(market),
    }.items():
        batch = 1 if key == "dense_build_and_price" or n > 800 else 16
        results[key] = measure(fn, batch, expected=ref)
    print(json.dumps(dict(platform=platform.platform(), steps=n, price=ref,
                          dense_array_bytes=sum(a.nbytes for a in arrays),
                          results=results), indent=2))


if __name__ == "__main__":
    main()
