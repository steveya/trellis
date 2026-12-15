# Native numerical pricing

Python owns request handling, instrument specifications, agent composition,
market binding and route eligibility. Every accelerated result must agree
with the reference on matched work and include an end-to-end comparison
with a vectorized alternative. Linear owns status.

| Ticket | Scope | Status |
| --- | --- | --- |
| QUA-1309 | Compact CRR American puts and supplied binomial lattice rollback | Done ([#901](https://github.com/steveya/trellis/pull/901)) |
| QUA-1310 | Reused directional factors and batched Heston ADI solves | Done ([#902](https://github.com/steveya/trellis/pull/902)) |
| QUA-1311 | Compact scalar execution for generated American put recipes | Done ([#904](https://github.com/steveya/trellis/pull/904)) |

## Generated American puts

At `d1ccd9798` the checked-in American put adapter and deterministic CRR tree
emitter request compact execution through `build_lattice(..., scalar_contract=contract)`.
They still resolve market inputs, compile the contract, honor dividend carry
and apply notional. At 500 steps the ordinary builder allocates 8,024,016
bytes for states, discounts and probabilities. The compact kernel uses two
501-element multiplier arrays and two value rows, totaling 16,032 bytes of
double payload excluding temporary arrays and object overhead.

Run `python3 -m scripts.benchmark_agent_crr --steps 500` with the native
extension enabled. Compare the two adapter timings with the scalar helper
and the separate dense build and rollback timings. Code generation and
imports finish before the timer starts. The original primitive benchmark
below deliberately builds a mutable lattice and remains a dense control.

In a first local run with other tests active, the checked-in and freshly
generated adapters took about 0.122 ms each, versus 5.21 and 5.27 ms on
`139d132f6`. Market resolution and recipe compilation together took about
0.020 ms. These are illustrative timings, not a latency guarantee.

The tested paths include the configurable and fixed 2,000-step targets.
Across 362 seeded outputs, all 82 previously dense native calls used
compact rollback. Every value matched both the earlier code and disabled
native execution. T14 and T27 could not run as offline proof tasks because
the legacy manifest validator rejected their incomplete contracts on both
revisions. The comparisons exercised the emitted modules directly.

## Original measurements

The measured source matches the numerical code merged at `15b5622bb`.
With local test gates finished, run the two benchmark modules twice from a
checkout containing both compiled extensions. See the developer overview
for build instructions.

```sh
python3 -m scripts.benchmark_native_crr
python3 -m scripts.benchmark_native_adi
```

The table gives the range of two warm medians in milliseconds on an Apple
M1 Pro with CPython 3.10 and NumPy 2.2.6. Each median uses seven samples.
The native scalar and rollback microbenchmarks batch 32 calls per sample.
Other cases use one. These local observations exclude imports, compilation,
agent generation and data retrieval.

| Computation | Reference | Vectorized NumPy | C++ enabled |
| --- | ---: | ---: | ---: |
| Scalar CRR put helper | 208.3–209.9 | 1.85–1.92 | 0.095–0.096 |
| Compile, build and price on a dense lattice | 207.0–210.1 | 6.38–6.42 | 4.62–4.80 |
| Rollback on an existing lattice | 204.3–208.6 | unmeasured separately | 0.081–0.082 |
| Heston ADI result, 80 × 36 × 120 | 578.0–584.6 | 31.34–31.58 | 2.29–2.32 |

The one-year 500-step American put with spot and strike 100, rate 5%
and volatility 20% returned 6.088810110703037 in every mode. At that revision, compact
storage applied only to the scalar helper. Compiled agent recipes still
constructed and honored the entire dense lattice. Review added regression
tests for intermediate NaN states and replacement calibration strategies.

The one-year ATM Heston call returned 10.407673306569984 in all three
modes. Times include market binding, grid setup, interpolation and result
construction with transform diagnostics off. The C++ implementation moves
stencil evaluation inside the sweep, which the earlier 9.54 ms batched
solve prototype left in Python.

## Scope after review

Two local runs of `make gate-pr` passed. The merged source also passed
21 focused native tests. Clean native and pure wheels matched across 40
seeded cases each for compact prices, generated-adapter prices, ADI prices
and ADI initial variance bumps. These are comparisons to the existing
equations and discretizations. They do not establish model accuracy.

No production frequency data was available. In the earlier local study,
C++ and optimized NumPy took 32.34 and 32.51 ms for the Bermudan swaption,
and 31.62 and 32.43 ms for the callable bond. On the measured GBM path
loop, calling the same Apple vector exponential from Python brought
90.51 ms close to the platform-specific C++ prototype at 88.76 ms.
These three results did not justify extending the native build to those
routes. Reassess on representative traffic and target hardware.
