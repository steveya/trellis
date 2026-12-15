"""Run from the checkout with python -m scripts.benchmark_native_crr."""
from datetime import date
import json
import os
import platform
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace

import numpy as np

from trellis import _native
from trellis.core.market_state import MarketState
from trellis.curves.yield_curve import YieldCurve
from trellis.models import equity_option_tree as eq
from trellis.models.trees import algebra
from trellis.models.trees.lattice import _crr_factors
from trellis.models.vol_surface import FlatVol


def main():
    if _native.crr is None:
        raise RuntimeError("build trellis._crr before benchmarking")
    market = MarketState(as_of=date(2024, 11, 15), settlement=None,
                         discount=YieldCurve.flat(.05), vol_surface=FlatVol(.2))
    spec = SimpleNamespace(spot=100., strike=100., expiry_date=date(2025, 11, 15),
                           exercise_style="american", option_type="put")
    n = 500

    def build():
        r = eq.resolve_vanilla_equity_tree_inputs(market, spec)
        topology, mesh, model, contract = algebra.compile_lattice_recipe(algebra.with_control(
            algebra.equity_tree(model_family="crr", strike=r.strike, option_type=r.option_type),
            r.exercise_style))
        return algebra.build_lattice(topology, mesh, model, spot=r.spot, rate=r.rate,
                                     sigma=r.sigma, maturity=r.maturity, n_steps=n), contract

    def compact_numpy():
        r = eq.resolve_vanilla_equity_tree_inputs(market, spec)
        dt = r.maturity / n
        u, d, p = _crr_factors(r.sigma, dt, r.rate)
        df = np.exp(-r.rate * dt)
        j = np.arange(n+1)
        up, down = r.spot * u**j, d**j
        values = np.maximum(r.strike-up*down[::-1], 0.)
        for i in range(n-1, -1, -1):
            exercise = np.maximum(r.strike-up[:i+1]*down[i::-1], 0.)
            values = np.maximum(df*((1.-p)*values[:-1]+p*values[1:]), exercise)
        return float(values[0])

    def dense_numpy():
        lat, _ = build()
        values = np.maximum(spec.strike-lat._states[n, :, 0], 0.)
        for i in range(n-1, -1, -1):
            p = lat._probs[i, :i+1]
            values = lat._discounts[i, :i+1]*(p[:, 0]*values[:-1]+p[:, 1]*values[1:])
            np.maximum(values, np.maximum(spec.strike-lat._states[i, :i+1, 0], 0.), out=values)
        return float(values[0])

    lat, claim = build()
    calls = {"scalar": lambda: eq.price_vanilla_equity_option_tree(market, spec, n_steps=n),
             "primitive": lambda: algebra.price_on_lattice(*build()),
             "rollback": lambda: algebra.price_on_lattice(lat, claim)}
    ref = algebra.value_on_lattice(lat, claim).root_value
    rows = {}
    for mode in ("python", "numpy", "cpp"):
        os.environ["TRELLIS_DISABLE_NATIVE"] = "0" if mode == "cpp" else "1"
        cases = {"scalar": compact_numpy, "primitive": dense_numpy} if mode == "numpy" else calls
        for name, fn in cases.items():
            price = fn()
            np.testing.assert_allclose(price, ref, rtol=0, atol=1e-11)
            if mode == "cpp" and name == "rollback":
                assert lat._lattice_last_pricing_path == "fast_obstacle_cpp"
            batch = 32 if mode == "cpp" and name != "primitive" else 1
            samples = []
            for _ in range(7):
                start = perf_counter_ns()
                for _ in range(batch):
                    fn()
                samples.append((perf_counter_ns()-start)/batch/1e6)
            rows[f"{mode}_{name}"] = dict(ms=median(samples), samples=samples, price=price)
    print(json.dumps(dict(platform=platform.platform(), python=platform.python_version(),
                          numpy=np.__version__, steps=n, results=rows), indent=2))


if __name__ == "__main__":
    main()
