"""Matched public Heston ADI calls. Run with python -m scripts.benchmark_native_adi."""
from datetime import date
import json
import os
import platform
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from trellis import _native
from trellis.core.market_state import MarketState
from trellis.curves.yield_curve import YieldCurve
from trellis.models.pde import heston_adi


def factor(lower, diag, upper):
    a, b, c = [np.array(x, order="C", copy=True) for x in np.broadcast_arrays(lower, diag, upper)]
    c[0] /= b[0]
    for i in range(1, len(b)):
        b[i] -= a[i]*c[i-1]
        c[i] /= b[i]

    def solve(rhs):
        y = rhs.copy(order="C")
        y[0] /= b[0]
        for i in range(1, len(b)):
            y[i] = (y[i]-a[i]*y[i-1])/b[i]
        for i in range(len(b)-2, -1, -1):
            y[i] -= c[i]*y[i+1]
        return y

    return solve


def vectorized(s, v, y, edges, dt, h, r, kappa, theta, xi, rho):
    ds, dv = s[1], v[1]
    x, w = s[1:-1, None], v[None, 1:-1]
    sd = .5*v*x*x
    vd = .5*xi*xi*w
    drift = kappa*(theta-w)
    mixed = rho*xi*w*x
    da, db = sd/(ds*ds), .5*r*x/ds
    sl, sc, su = -h*(da-db), 1.-h*(-2.*da-r), -h*(da+db)
    spot = factor(sl, sc, su)
    va, vb = vd.T/(dv*dv), .5*drift.T/dv
    vl, vc, vu = -h*(va-vb), 1.-h*(-2.*va), -h*(va+vb)
    variance = factor(vl, np.broadcast_to(vc, (len(v)-2, len(s))), vu)
    a, b, cross = (np.zeros_like(y) for _ in range(3))
    for low, high in edges:
        a[1:-1] = (sd*((y[:-2]-2*y[1:-1]+y[2:])/(ds*ds))
                   + r*x*((y[2:]-y[:-2])/(2*ds))-r*y[1:-1])
        b[:, 1:-1] = (vd*((y[:, :-2]-2*y[:, 1:-1]+y[:, 2:])/(dv*dv))
                      + drift*((y[:, 2:]-y[:, :-2])/(2*dv)))
        cross[1:-1, 1:-1] = mixed*((y[2:, 2:]-y[2:, :-2]-y[:-2, 2:]+y[:-2, :-2])/(4*ds*dv))
        z = y+dt*(a+b+cross)-h*a
        z[1] -= sl[0]*low
        z[-2] -= su[-1]*high
        z[1:-1] = spot(z[1:-1])
        z[0], z[-1] = low, high
        z -= h*b
        z[:, 1] -= vl[0]*z[:, 0]
        z[:, -2] -= vu[-1]*z[:, -1]
        z[:, 1:-1] = variance(z[:, 1:-1].T).T
        z[0], z[-1] = low, high
        z[:, 0], z[:, -1] = z[:, 1], z[:, -2]
        y = z
    return y.tobytes()


def main():
    if _native.adi is None:
        raise RuntimeError("build trellis._adi before benchmarking")
    day = date(2024, 11, 15)
    market = MarketState(as_of=day, settlement=day, discount=YieldCurve.flat(.05), spot=100.)
    spec = SimpleNamespace(spot=100., strike=100., notional=1., expiry_date=date(2025, 11, 15),
                           option_type="call", kappa=2., theta=.04, v0=.04, xi=.3, rho=-.6)

    def call():
        return heston_adi.price_heston_option_adi_pde_result(market, spec).price

    results = {}
    for mode in ("python", "numpy", "cpp"):
        os.environ["TRELLIS_DISABLE_NATIVE"] = "1" if mode == "python" else "0"
        backend = vectorized if mode == "numpy" else _native.adi.advance
        with patch.object(_native.adi, "advance", backend):
            price = call()
            if mode != "python":
                np.testing.assert_allclose(price, results["python"]["price"], rtol=0, atol=1e-11)
            samples = []
            for _ in range(7):
                start = perf_counter_ns()
                call()
                samples.append((perf_counter_ns()-start)/1e6)
            results[mode] = dict(ms=median(samples), samples=samples, price=price)
    print(json.dumps(dict(platform=platform.platform(), python=platform.python_version(),
                          numpy=np.__version__, grid=[80, 36, 120], results=results), indent=2))


if __name__ == "__main__":
    main()
